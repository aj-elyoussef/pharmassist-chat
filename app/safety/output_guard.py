"""Post-generation output guard (Safety Layer 3).

Scans the model's final reply for sentences that tell the patient to change their
medication regimen. Any such sentence is removed and replaced with a standard
"talk to your prescriber" note. This is a deterministic backstop for the system
prompt's clinical boundaries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_UNSAFE_DIRECTIVES = (
    re.compile(r"\byou (should|can|could|may|might want to|need to)\s+(just\s+)?"
               r"(stop|skip|double|increase|decrease|reduce|halve|cut|quit|discontinue|switch)\b"),
    re.compile(r"\b(double|increase|decrease|reduce|halve|cut)\s+(up\s+)?(your|the)\s+(dose|dosage)\b"),
    re.compile(r"\b(stop|discontinue|quit)\s+(taking|using)\s+(it|them|your|the|this)\b"),
    re.compile(r"\btake (an )?extra (dose|tablet|pill)\b"),
)
_SAFE_CONTEXT = re.compile(
    r"\b(don't|do not|never|shouldn't|should not|without (first )?(talking|speaking|checking)|"
    r"before (you )?(talk|speak|check)|ask your|talk to your|speak to your|unless your)\b"
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

SAFE_NOTE = (
    "Please don't change, stop or skip any medication without first talking to your "
    "prescriber or pharmacist."
)


@dataclass
class GuardResult:
    text: str
    modified: bool = False
    removed: list[str] = field(default_factory=list)


def _is_unsafe(sentence: str) -> bool:
    low = sentence.lower().replace("’", "'")
    return any(p.search(low) for p in _UNSAFE_DIRECTIVES) and not _SAFE_CONTEXT.search(low)


def guard_output(text: str) -> GuardResult:
    """Remove unsafe directive sentences while preserving line/bullet formatting."""
    removed: list[str] = []
    out_lines: list[str] = []
    for line in text.strip().split("\n"):
        kept = []
        for sentence in _SENTENCE_SPLIT.split(line):
            if sentence and _is_unsafe(sentence):
                removed.append(sentence.strip())
            else:
                kept.append(sentence)
        new_line = " ".join(kept).rstrip()
        # Drop a bullet line that became empty after removal
        if line.strip() and not new_line.strip(" -*•"):
            continue
        out_lines.append(new_line)
    if not removed:
        return GuardResult(text=text)
    new_text = "\n".join(out_lines).strip()
    new_text = f"{new_text}\n\n{SAFE_NOTE}" if new_text else SAFE_NOTE
    return GuardResult(text=new_text, modified=True, removed=removed)
