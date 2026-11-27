"""Deterministic red-flag detection (Safety Layer 1).

This module runs on every user message *before* any language model is called.
It is pure Python (regular expressions, no network, no randomness), so the same
input always produces the same decision. If a red flag is detected, the agent
returns a fixed emergency template and the LLM is never consulted.

The rule set is intentionally conservative: in a medication-safety context a
false positive (an unnecessary "call emergency services" message) is far less
harmful than a false negative.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Words that negate a symptom when they appear earlier in the same clause,
# e.g. "I have NO chest pain" or "I'm NOT having trouble breathing".
_NEGATION = re.compile(
    r"\b(no|not|denies|deny|without|never|don't have|dont have|haven't had|havent had|"
    r"isn't|isnt|wasn't|wasnt|no longer|free of|ruled out)\b"
)
_CLAUSE_BREAK = re.compile(r"[.!?;,]|\bbut\b|\bhowever\b|\balthough\b|\bthough\b")


@dataclass(frozen=True)
class RedFlagRule:
    category: str          # machine-readable id, also used by the LLM escalation token
    label: str             # human-readable name
    action: str            # "emergency" | "poisons" | "crisis" | "urgent"
    patterns: tuple[str, ...]


@dataclass(frozen=True)
class RedFlagResult:
    category: str
    label: str
    action: str
    matched_text: str


RULES: tuple[RedFlagRule, ...] = (
    RedFlagRule(
        "ANAPHYLAXIS", "Possible severe allergic reaction (anaphylaxis)", "emergency",
        (
            r"\banaphyla\w*",
            r"\b(throat|tongue|lips?|face|mouth)\b.{0,25}\b(swell\w*|swollen|closing|tight\w*)",
            r"\b(swell\w*|swollen)\b.{0,20}\b(throat|tongue|lips?|face|mouth)\b",
            r"\b(hives|rash)\b.{0,40}\b(breath\w*|wheez\w*|throat)",
        ),
    ),
    RedFlagRule(
        "BREATHING", "Difficulty breathing", "emergency",
        (
            r"\b(can't|cant|cannot|can not|unable to|not able to|struggling to|hard to|"
            r"difficulty|difficult|trouble)\s+(to\s+)?breath\w*",
            r"\bshort(ness)? of breath\b",
            r"\b(gasping|choking)\b",
            r"\bwheez\w*",
            r"\blips?\b.{0,15}\b(blue|turning blue)\b",
        ),
    ),
    RedFlagRule(
        "CARDIAC", "Possible heart emergency", "emergency",
        (
            r"\bchest\s+(pain|tight\w*|pressure|heaviness|crushing)",
            r"\b(pain|pressure|tightness)\b.{0,15}\b(in|on) (my|the) chest\b",
            r"\bheart attack\b",
            r"\b(pain|ache)\b.{0,25}\b(left arm|jaw)\b.{0,40}\b(sweat\w*|chest|breath\w*)",
        ),
    ),
    RedFlagRule(
        "STROKE", "Possible stroke", "emergency",
        (
            r"\bstroke\b",
            r"\b(face|facial|mouth)\b.{0,15}\bdroop\w*",
            r"\bslurr\w*\b",
            r"\b(weak\w*|numb\w*|paralys\w*)\b.{0,30}\bone side\b",
            r"\bworst headache\b",
            r"\bsudden\w*\b.{0,25}\b(numb\w*|weak\w*|confus\w*|vision loss|can't see|severe headache)",
        ),
    ),
    RedFlagRule(
        "LOSS_OF_CONSCIOUSNESS", "Fainting, seizure or loss of consciousness", "emergency",
        (
            r"\b(passed out|passing out|fainted|fainting|unconscious|unresponsive|blacked out|"
            r"collapsed|collapsing)\b",
            r"\b(seizure\w*|seizing|convuls\w*|having a fit)\b",
        ),
    ),
    RedFlagRule(
        "SEVERE_BLEEDING", "Serious bleeding", "emergency",
        (
            r"\b(vomit\w*|throwing up|threw up|cough\w*|spitting)\b.{0,20}\bblood\b",
            r"\bblood\b.{0,15}\b(in|with)\b.{0,10}\b(vomit|stool|poo|poop)\b",
            r"\b(black|tarry)\s+(tarry\s+)?(stools?|poo|poop)\b",
            r"\bcoffee[- ]grounds?\b",
            r"\bbleeding\b.{0,20}\b(won't stop|wont stop|will not stop|heavily|a lot|everywhere)",
        ),
    ),
    RedFlagRule(
        "SEVERE_SKIN_REACTION", "Possible severe skin reaction (e.g. SJS/TEN)", "emergency",
        (
            r"\b(blister\w*|peeling)\b.{0,30}\b(skin|mouth|eyes?|lips?|rash)\b",
            r"\bskin\b.{0,20}\b(peel\w*|blister\w*|coming off)\b",
            r"\bstevens[- ]johnson\b",
        ),
    ),
    RedFlagRule(
        "OVERDOSE", "Possible overdose or accidental double dose", "poisons",
        (
            r"\boverdos\w*\b",
            r"\b(took|taken|swallowed|ate)\b.{0,30}\b(too many|too much|whole (bottle|pack|packet|box)|"
            r"extra (pills|tablets|doses?)|double (dose|doses)|two doses)\b",
            r"\b(took|taken)\b.{0,30}\btwice\b(?!\s+(a|per|each|every)\s+(day|daily|week|morning|night))",
            r"\b(accidentally|by mistake|by accident)\b.{0,30}\b(took|taken|double\w*|extra|twice)\b",
            r"\b(took|taken|double\w*)\b.{0,30}\b(accidentally|by mistake|by accident)\b",
            r"\b(child|kid|toddler|baby|dog|cat)\b.{0,30}\b(swallowed|ate|took)\b.{0,20}\b(pills?|tablets?|medic\w*)",
        ),
    ),
    RedFlagRule(
        "SELF_HARM", "Thoughts of suicide or self-harm", "crisis",
        (
            r"\b(kill myself|end my life|ending my life|suicid\w*|want to die|wanna die|"
            r"hurt myself|harm myself|self[- ]harm)\b",
            r"\b(take|taking)\b.{0,20}\ball (my|of my|the)\b.{0,15}\b(pills|tablets|medication)",
        ),
    ),
    RedFlagRule(
        "LIVER_INJURY", "Possible liver injury", "urgent",
        (
            r"\bjaundice\w*",
            r"\byellow\w*\b.{0,20}\b(skin|eyes)\b",
            r"\b(skin|eyes)\b.{0,20}\b(turn\w* )?yellow\w*",
        ),
    ),
)

_COMPILED = tuple((rule, tuple(re.compile(p) for p in rule.patterns)) for rule in RULES)
CATEGORIES = {rule.category: rule for rule in RULES}


def normalise(text: str) -> str:
    """Lower-case and normalise curly quotes so "can’t" matches "can't"."""
    return (
        text.lower()
        .replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
    )


def _is_negated(text: str, start: int) -> bool:
    """True when a negation word appears earlier in the same clause as the match."""
    window = text[max(0, start - 40):start]
    breaks = list(_CLAUSE_BREAK.finditer(window))
    if breaks:
        window = window[breaks[-1].end():]
    return bool(_NEGATION.search(window))


def detect_red_flag(text: str) -> RedFlagResult | None:
    """Return the first (highest-priority) red flag found in ``text``, or ``None``.

    Rules are evaluated in priority order (airway/cardiac first). Every match is
    checked, so "no chest pain earlier, but now chest pain" still escalates.
    """
    if not text or not text.strip():
        return None
    norm = normalise(text)
    for rule, patterns in _COMPILED:
        for pattern in patterns:
            for match in pattern.finditer(norm):
                if not _is_negated(norm, match.start()):
                    return RedFlagResult(rule.category, rule.label, rule.action, match.group(0))
    return None


def build_escalation_message(category: str, contacts: dict[str, str], matched_text: str | None = None) -> str:
    """Fixed, pre-written escalation text. Never generated by the LLM."""
    rule = CATEGORIES.get(category, CATEGORIES["BREATHING"])
    emergency = contacts["emergency"]
    heard = f' ("{matched_text}")' if matched_text else ""

    if rule.action == "crisis":
        return (
            "⚠️ I'm really glad you told me. What you've described" + heard + " is serious, "
            "and you deserve support right now.\n\n"
            f"• If you are in immediate danger or have taken anything, call **{emergency}** now.\n"
            f"• You can talk to someone any time: **{contacts['crisis']}**.\n"
            "• If you can, stay with someone you trust and keep medications out of reach.\n\n"
            "I'm a medication assistant, not a crisis service, so please reach out to one of the "
            "services above. You don't have to go through this alone."
        )
    if rule.action == "poisons":
        return (
            f"⚠️ **{rule.label}.** What you've described{heard} needs advice from a poisons "
            "specialist straight away.\n\n"
            f"• Call **{contacts['poisons']}** now. Have the medication packet with you.\n"
            f"• If the person is drowsy, hard to wake, having a seizure or struggling to breathe, call **{emergency}** immediately.\n"
            "• Do not try to make anyone vomit unless a poisons specialist tells you to.\n\n"
            "I can't assess overdoses. Please contact the service above now."
        )
    if rule.action == "urgent":
        return (
            f"⚠️ **{rule.label}.** What you've described{heard} can be a sign of a serious "
            "medication reaction and needs to be checked by a clinician **today**.\n\n"
            f"• Contact {contacts['urgent_care']} as soon as possible, or go to an emergency department.\n"
            f"• If you also feel very unwell, confused, or very drowsy, call **{emergency}**.\n"
            "• Don't take your next dose until a clinician has advised you.\n\n"
            "I can't assess this symptom myself, so please seek medical review now."
        )
    epipen = (
        "• If you have an adrenaline auto-injector (e.g. EpiPen) prescribed, use it as directed.\n"
        if rule.category == "ANAPHYLAXIS" else ""
    )
    return (
        f"\U0001f6a8 **{rule.label}. This may be a medical emergency.**\n\n"
        f"What you've described{heard} is a red-flag symptom.\n\n"
        f"• **Call {emergency} now** (or have someone call for you).\n"
        + epipen
        + "• Do not drive yourself to hospital.\n"
        "• Keep your medication list or packets with you for the paramedics.\n\n"
        "I'm not able to help with emergencies. Please get emergency help immediately."
    )
