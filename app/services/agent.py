"""PharmAssist conversational agent.

Message pipeline (every turn):

    user text
      -> [Layer 1] deterministic red-flag rules  --match--> fixed emergency template (LLM skipped)
      -> Claude + tools (openFDA, schedule, dose log, adherence), with SQLite history
      -> [Layer 2] escalation-token check        --token--> fixed emergency template
      -> [Layer 3] output guard (removes "stop/double your dose" style directives)
      -> reply saved to SQLite and returned
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from app.config import Settings
from app.safety.output_guard import guard_output
from app.safety.prompts import build_system_prompt, extract_escalation_category
from app.safety.red_flags import CATEGORIES, build_escalation_message, detect_red_flag
from app.services.memory import MemoryStore
from app.services.openfda import OpenFDAClient
from app.services.tools import TOOL_DEFINITIONS, ToolExecutor

log = logging.getLogger(__name__)

DEMO_MODE_REPLY = (
    "PharmAssist is running in **demo mode** (no ANTHROPIC_API_KEY is set), so I can't hold a "
    "full conversation yet. Red-flag safety checks are still active, and you can use the "
    "medication schedule panel and the /api endpoints. Add your API key to `.env` to enable chat."
)
LLM_ERROR_REPLY = (
    "Sorry, I couldn't reach the assistant service just now. Please try again in a moment. "
    "If you have a new or worrying symptom, contact your pharmacist or doctor."
)


class LLMClient(Protocol):
    """The subset of ``anthropic.Anthropic`` used here (makes testing with fakes easy)."""

    messages: Any


@dataclass
class ChatResult:
    session_id: str
    reply: str
    escalated: bool = False
    escalation: dict[str, Any] | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    guard_modified: bool = False
    mode: str = "llm"


def _block_to_dict(block: Any) -> dict[str, Any]:
    btype = getattr(block, "type", None)
    if btype == "text":
        return {"type": "text", "text": block.text}
    if btype == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return {"type": btype}


def _normalise_history(history: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Anthropic requires alternating roles starting with 'user'; merge any repeats."""
    msgs: list[dict[str, Any]] = []
    for item in history:
        if msgs and msgs[-1]["role"] == item["role"]:
            msgs[-1]["content"] += "\n\n" + item["content"]
        else:
            msgs.append({"role": item["role"], "content": item["content"]})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


class PharmAssistAgent:
    def __init__(
        self,
        settings: Settings,
        store: MemoryStore,
        fda: OpenFDAClient,
        llm: LLMClient | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.fda = fda
        self.llm = llm

    # ------------------------------------------------------------------
    def _escalate(self, session_id: str, category: str, layer: str, matched: str | None,
                  locale: str, tool_calls: list | None = None) -> ChatResult:
        contacts = self.settings.contacts(locale)
        reply = build_escalation_message(category, contacts, matched)
        self.store.log_escalation(session_id, category, layer, matched)
        self.store.add_message(session_id, "assistant", reply)
        rule = CATEGORIES.get(category)
        return ChatResult(
            session_id=session_id,
            reply=reply,
            escalated=True,
            escalation={
                "category": category,
                "label": rule.label if rule else category,
                "action": rule.action if rule else "emergency",
                "layer": layer,
                "emergency_number": contacts["emergency"],
            },
            tool_calls=tool_calls or [],
            mode="escalation",
        )

    def handle_message(self, session_id: str | None, text: str) -> ChatResult:
        session_id = self.store.ensure_session(session_id, self.settings.default_locale)
        session = self.store.get_session(session_id) or {}
        locale = session.get("locale", self.settings.default_locale)
        text = text.strip()
        self.store.add_message(session_id, "user", text)

        # ---- Layer 1: deterministic rules, before any model call --------
        flag = detect_red_flag(text)
        if flag:
            return self._escalate(session_id, flag.category, "rules", flag.matched_text, locale)

        if self.llm is None:
            self.store.add_message(session_id, "assistant", DEMO_MODE_REPLY)
            return ChatResult(session_id=session_id, reply=DEMO_MODE_REPLY, mode="demo")

        contacts = self.settings.contacts(locale)
        system = build_system_prompt(
            locale=locale,
            emergency_number=contacts["emergency"],
            today=date.today().isoformat(),
            previously_escalated=bool(session.get("escalated")),
        )
        messages = _normalise_history(self.store.get_history(session_id, self.settings.history_turns))
        executor = ToolExecutor(self.store, self.fda, session_id)
        tool_calls: list[dict[str, Any]] = []
        final_text = ""

        try:
            for _ in range(self.settings.max_tool_rounds + 1):
                response = self.llm.messages.create(
                    model=self.settings.claude_model,
                    max_tokens=self.settings.max_tokens,
                    system=system,
                    tools=TOOL_DEFINITIONS,
                    messages=messages,
                )
                blocks = list(response.content)
                text_parts = [b.text for b in blocks if getattr(b, "type", None) == "text"]

                # Layer 2 can fire at any round, even alongside a tool call
                category = extract_escalation_category("\n".join(text_parts))
                if category:
                    return self._escalate(session_id, category if category in CATEGORIES else "BREATHING",
                                          "llm", None, locale, tool_calls)

                tool_uses = [b for b in blocks if getattr(b, "type", None) == "tool_use"]
                if response.stop_reason != "tool_use" or not tool_uses:
                    final_text = "\n".join(text_parts).strip()
                    break

                messages.append({"role": "assistant", "content": [_block_to_dict(b) for b in blocks]})
                results = []
                for tu in tool_uses:
                    output = executor.execute(tu.name, tu.input)
                    tool_calls.append({"name": tu.name, "input": tu.input, "ok": "error" not in output})
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": tu.id,
                        "content": _json(output),
                        **({"is_error": True} if "error" in output else {}),
                    })
                messages.append({"role": "user", "content": results})
            else:
                final_text = "I wasn't able to finish that request. Could you rephrase it?"
        except Exception:  # pragma: no cover - network/SDK failures
            log.exception("Claude request failed")
            self.store.add_message(session_id, "assistant", LLM_ERROR_REPLY)
            return ChatResult(session_id=session_id, reply=LLM_ERROR_REPLY, tool_calls=tool_calls, mode="error")

        if not final_text:
            final_text = "I'm not sure how to help with that. Could you tell me a bit more?"

        # ---- Layer 3: output guard --------------------------------------
        guarded = guard_output(final_text)
        if guarded.modified:
            log.warning("Output guard removed %d sentence(s) in session %s", len(guarded.removed), session_id)

        self.store.add_message(session_id, "assistant", guarded.text)
        return ChatResult(
            session_id=session_id,
            reply=guarded.text,
            tool_calls=tool_calls,
            sources=executor.sources,
            guard_modified=guarded.modified,
        )


def _json(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, default=str)
