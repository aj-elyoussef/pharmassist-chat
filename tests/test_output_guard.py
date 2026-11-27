"""Layer 3: output guard."""

from app.safety.output_guard import SAFE_NOTE, guard_output


def test_removes_unsafe_directive():
    result = guard_output("Dizziness is listed. You should stop taking it for a few days. Drink water.")
    assert result.modified
    assert "stop taking it" not in result.text
    assert "Drink water." in result.text
    assert SAFE_NOTE in result.text


def test_removes_dose_change_bullet_but_keeps_formatting():
    text = "Here is what I found:\n- Headache is listed.\n- Double your dose if it persists.\n- Ask your pharmacist."
    result = guard_output(text)
    assert result.modified
    assert "Double your dose" not in result.text
    assert "- Headache is listed." in result.text and "- Ask your pharmacist." in result.text


def test_keeps_safe_phrasing():
    text = "Please don't stop taking it without talking to your doctor first."
    result = guard_output(text)
    assert not result.modified
    assert result.text == text


def test_leaves_normal_reply_untouched():
    text = "Cough is listed as a common side effect of lisinopril."
    assert guard_output(text).text == text
