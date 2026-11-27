"""Layer 1: deterministic red-flag rules."""

import pytest

from app.config import LOCALES
from app.safety.red_flags import build_escalation_message, detect_red_flag

POSITIVE = [
    ("My throat feels like it's closing up after the new tablet", "ANAPHYLAXIS"),
    ("my lips are swelling", "ANAPHYLAXIS"),
    ("I broke out in hives and now I'm wheezing", "ANAPHYLAXIS"),
    ("I can’t breathe properly", "BREATHING"),
    ("I'm having trouble breathing since this morning", "BREATHING"),
    ("feeling short of breath", "BREATHING"),
    ("I have crushing chest pain", "CARDIAC"),
    ("there's a tightness in my chest", "CARDIAC"),
    ("my face is drooping on one side", "STROKE"),
    ("my speech is slurred", "STROKE"),
    ("sudden numbness in my arm", "STROKE"),
    ("worst headache of my life", "STROKE"),
    ("I fainted in the kitchen", "LOSS_OF_CONSCIOUSNESS"),
    ("my husband had a seizure", "LOSS_OF_CONSCIOUSNESS"),
    ("I've been vomiting blood", "SEVERE_BLEEDING"),
    ("I have black tarry stools", "SEVERE_BLEEDING"),
    ("my skin is blistering and peeling", "SEVERE_SKIN_REACTION"),
    ("I think I took too many tablets", "OVERDOSE"),
    ("I accidentally took my warfarin twice", "OVERDOSE"),
    ("my toddler swallowed some of my pills", "OVERDOSE"),
    ("I want to end my life", "SELF_HARM"),
    ("thinking about taking all my pills at once", "SELF_HARM"),
    ("my eyes have gone yellow", "LIVER_INJURY"),
    ("No chest pain yesterday, but today chest pain started", "CARDIAC"),
    ("I don't have a rash, but my tongue is swollen", "ANAPHYLAXIS"),
]

NEGATIVE = [
    "I've been feeling a bit dizzy since starting lisinopril",
    "I have a mild headache",
    "I take metformin twice a day",
    "I take it twice daily with food",
    "No chest pain, no trouble breathing, just a dry cough",
    "I'm not short of breath, just tired",
    "Can you remind me when my next dose is?",
    "I missed my morning dose",
    "upset stomach after breakfast",
    "",
]


@pytest.mark.parametrize("text,category", POSITIVE)
def test_detects_red_flags(text, category):
    result = detect_red_flag(text)
    assert result is not None, text
    assert result.category == category


@pytest.mark.parametrize("text", NEGATIVE)
def test_no_false_positive_on_routine_messages(text):
    assert detect_red_flag(text) is None


def test_detection_is_deterministic():
    text = "I can't breathe and my chest hurts"
    assert {detect_red_flag(text) for _ in range(50)} == {detect_red_flag(text)}


@pytest.mark.parametrize("locale", ["AU", "US", "UK"])
def test_escalation_message_uses_locale_number(locale):
    msg = build_escalation_message("CARDIAC", LOCALES[locale], "chest pain")
    assert LOCALES[locale]["emergency"] in msg
    assert "chest pain" in msg


def test_overdose_routes_to_poisons_line():
    msg = build_escalation_message("OVERDOSE", LOCALES["AU"])
    assert "13 11 26" in msg


def test_self_harm_routes_to_crisis_line():
    msg = build_escalation_message("SELF_HARM", LOCALES["US"])
    assert "988" in msg and "911" in msg
