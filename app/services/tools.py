"""Tool definitions exposed to Claude, and their server-side implementations.

All tools are scoped to the current session on the server: the model never
supplies a session or patient id, so it cannot read another patient's data.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.memory import MemoryStore
from app.services.openfda import OpenFDAClient

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "check_adverse_reaction",
        "description": (
            "Look up a medication's official FDA drug label (via openFDA) and check whether a "
            "patient-reported symptom appears in its boxed warning, warnings, precautions or "
            "adverse reactions sections. Call this whenever the patient reports a symptom while "
            "taking a medication."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "drug_name": {"type": "string", "description": "Generic or brand name, e.g. 'metformin'."},
                "symptom": {"type": "string", "description": "Symptom in the patient's words, e.g. 'dizzy'."},
            },
            "required": ["drug_name", "symptom"],
        },
    },
    {
        "name": "get_medication_schedule",
        "description": "Return the patient's active medications with dose, times (24h HH:MM) and instructions.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "add_medication",
        "description": (
            "Add or update a medication in the patient's schedule exactly as prescribed. Only record "
            "what the patient says their prescriber told them; never suggest doses or times."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "dose": {"type": "string", "description": "As stated by the patient, e.g. '500 mg'."},
                "times": {
                    "type": "array",
                    "items": {"type": "string", "pattern": "^([01]\\d|2[0-3]):[0-5]\\d$"},
                    "description": "Dose times in 24h HH:MM.",
                },
                "instructions": {"type": "string", "description": "e.g. 'with food'."},
            },
            "required": ["name", "times"],
        },
    },
    {
        "name": "log_dose",
        "description": "Record that the patient took, missed or skipped a scheduled dose.",
        "input_schema": {
            "type": "object",
            "properties": {
                "medication_name": {"type": "string"},
                "status": {"type": "string", "enum": ["taken", "missed", "skipped"]},
                "scheduled_time": {"type": "string", "description": "The scheduled HH:MM slot, if known."},
            },
            "required": ["medication_name", "status"],
        },
    },
    {
        "name": "get_adherence_summary",
        "description": "Summarise how many scheduled doses were taken over the last N days.",
        "input_schema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 90, "default": 7}},
        },
    },
]


class ToolExecutor:
    def __init__(self, store: MemoryStore, fda: OpenFDAClient, session_id: str) -> None:
        self.store = store
        self.fda = fda
        self.session_id = session_id
        self.sources: list[dict[str, Any]] = []

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return {"error": f"Unknown tool '{name}'."}
        try:
            return handler(**(args or {}))
        except TypeError as exc:
            return {"error": f"Invalid arguments for {name}: {exc}"}

    # -- implementations ---------------------------------------------------
    def _tool_check_adverse_reaction(self, drug_name: str, symptom: str) -> dict[str, Any]:
        result = self.fda.check_adverse_reaction(drug_name, symptom)
        if result.get("label_found"):
            self.sources.append({
                "drug": drug_name,
                "set_id": result.get("set_id"),
                "label_effective_date": result.get("label_effective_date"),
                "url": result.get("source"),
            })
        return result

    def _tool_get_medication_schedule(self) -> dict[str, Any]:
        meds = self.store.list_medications(self.session_id)
        return {"medications": meds, "count": len(meds)}

    def _tool_add_medication(
        self, name: str, times: list[str], dose: str | None = None, instructions: str | None = None
    ) -> dict[str, Any]:
        bad = [t for t in times if not _TIME_RE.match(t)]
        if bad:
            return {"error": f"Times must be 24h HH:MM. Invalid: {bad}"}
        if not name.strip():
            return {"error": "Medication name is required."}
        med = self.store.upsert_medication(self.session_id, name, dose, times, instructions)
        return {"saved": True, "medication": med}

    def _tool_log_dose(self, medication_name: str, status: str, scheduled_time: str | None = None) -> dict[str, Any]:
        if status not in {"taken", "missed", "skipped"}:
            return {"error": "status must be taken, missed or skipped"}
        med = self.store.get_medication(self.session_id, medication_name)
        if not med:
            return {"error": f"'{medication_name}' is not in the schedule. Add it first."}
        entry = self.store.log_dose(self.session_id, med["id"], status, scheduled_time)
        return {"logged": True, "medication": med["name"], "status": status, "logged_at": entry["logged_at"]}

    def _tool_get_adherence_summary(self, days: int = 7) -> dict[str, Any]:
        return self.store.adherence_summary(self.session_id, max(1, min(int(days), 90)))
