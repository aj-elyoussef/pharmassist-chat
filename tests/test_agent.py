"""Agent pipeline with a fake Claude client."""

from app.services.agent import PharmAssistAgent
from tests.conftest import FakeLLM, response, text_block, tool_block


def make_agent(settings, store, fda, scripted):
    llm = FakeLLM(scripted)
    return PharmAssistAgent(settings, store, fda, llm), llm


def test_red_flag_bypasses_llm(settings, store, fda):
    agent, llm = make_agent(settings, store, fda, [])
    result = agent.handle_message(None, "My tongue is swelling and I can't breathe")
    assert result.escalated and result.escalation["layer"] == "rules"
    assert "000" in result.reply
    assert llm.calls == []  # the model was never called
    assert store.get_session(result.session_id)["escalated"] == 1


def test_side_effect_question_uses_openfda_tool(settings, store, fda):
    scripted = [
        response(tool_block("check_adverse_reaction", {"drug_name": "lisinopril", "symptom": "dizzy"}),
                 stop_reason="tool_use"),
        response(text_block("Dizziness is listed in the FDA drug label (openFDA) for lisinopril.")),
    ]
    agent, llm = make_agent(settings, store, fda, scripted)
    result = agent.handle_message(None, "I've felt dizzy since starting lisinopril")

    assert not result.escalated
    assert result.tool_calls[0]["name"] == "check_adverse_reaction"
    assert result.sources and result.sources[0]["set_id"] == "test-set-id-lisinopril-0001"
    # Second call must carry the tool_result back to the model
    tool_result = llm.calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "dizziness" in tool_result["content"].lower()
    # System prompt carries the guardrails and locale
    assert "[[ESCALATE:CATEGORY]]" in llm.calls[0]["system"] and "000" in llm.calls[0]["system"]


def test_llm_escalation_token_is_replaced_by_template(settings, store, fda):
    scripted = [response(text_block("[[ESCALATE:CARDIAC]]"))]
    agent, _ = make_agent(settings, store, fda, scripted)
    # phrased to slip past the rules so Layer 2 is exercised
    result = agent.handle_message(None, "it feels like an elephant is sitting on me")
    assert result.escalated and result.escalation["layer"] == "llm"
    assert "[[ESCALATE" not in result.reply and "000" in result.reply


def test_output_guard_applied(settings, store, fda):
    scripted = [response(text_block("Headache is common. You should stop taking it until it passes."))]
    agent, _ = make_agent(settings, store, fda, scripted)
    result = agent.handle_message(None, "I have a headache on lisinopril")
    assert result.guard_modified
    assert "stop taking it" not in result.reply


def test_schedule_tools_and_memory(settings, store, fda):
    scripted = [
        response(tool_block("add_medication", {"name": "Metformin", "dose": "500 mg", "times": ["08:00", "20:00"]}),
                 stop_reason="tool_use"),
        response(text_block("Saved metformin 500 mg at 08:00 and 20:00.")),
        response(tool_block("log_dose", {"medication_name": "metformin", "status": "taken"}, "toolu_2"),
                 stop_reason="tool_use"),
        response(text_block("Logged.")),
    ]
    agent, llm = make_agent(settings, store, fda, scripted)
    first = agent.handle_message(None, "Add metformin 500 mg at 8am and 8pm")
    agent.handle_message(first.session_id, "I took my metformin")

    assert store.list_medications(first.session_id)[0]["name"] == "Metformin"
    assert store.recent_dose_logs(first.session_id)[0]["status"] == "taken"
    # Conversation memory: third model call sees the earlier turns
    roles = [m["role"] for m in llm.calls[2]["messages"]]
    assert roles[:3] == ["user", "assistant", "user"]


def test_invalid_tool_args_return_error_to_model(settings, store, fda):
    scripted = [
        response(tool_block("add_medication", {"name": "Aspirin", "times": ["8am"]}), stop_reason="tool_use"),
        response(text_block("Could you give the time as HH:MM?")),
    ]
    agent, llm = make_agent(settings, store, fda, scripted)
    result = agent.handle_message(None, "add aspirin at 8am")
    assert result.tool_calls[0]["ok"] is False
    assert llm.calls[1]["messages"][-1]["content"][0]["is_error"] is True


def test_demo_mode_without_api_key(settings, store, fda):
    agent = PharmAssistAgent(settings, store, fda, llm=None)
    assert agent.handle_message(None, "hello").mode == "demo"
    # safety still works in demo mode
    assert agent.handle_message(None, "I took too many pills").escalated
