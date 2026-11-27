"""SQLite memory store."""


def test_session_and_history(store):
    sid = store.create_session("US")
    store.add_message(sid, "user", "hi")
    store.add_message(sid, "assistant", "hello")
    assert [m["role"] for m in store.get_history(sid)] == ["user", "assistant"]
    assert store.get_session(sid)["locale"] == "US"
    assert len(store.get_history(sid, limit=1)) == 1


def test_medication_upsert_and_adherence(store):
    sid = store.create_session()
    store.upsert_medication(sid, "Metformin", "500 mg", ["20:00", "08:00"], "with food")
    store.upsert_medication(sid, "metformin", None, ["08:00", "20:00"], None)  # update, same key
    meds = store.list_medications(sid)
    assert len(meds) == 1 and meds[0]["dose"] == "500 mg" and meds[0]["times"] == ["08:00", "20:00"]

    med_id = meds[0]["id"]
    store.log_dose(sid, med_id, "taken", "08:00")
    summary = store.adherence_summary(sid, days=7)
    assert summary["medications"][0]["expected"] == 2  # added today: 2 slots
    assert summary["overall_adherence_percent"] == 50.0


def test_escalation_marks_session(store):
    sid = store.create_session()
    store.log_escalation(sid, "CARDIAC", "rules", "chest pain")
    assert store.get_session(sid)["escalated"] == 1
    assert store.list_escalations(sid)[0]["category"] == "CARDIAC"


def test_sessions_are_isolated(store):
    a, b = store.create_session(), store.create_session()
    store.upsert_medication(a, "Aspirin", "100 mg", ["08:00"])
    assert store.list_medications(b) == []
