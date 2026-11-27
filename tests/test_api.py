"""HTTP API tests (require fastapi + httpx, installed via requirements-dev.txt)."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402


@pytest.fixture
def client(settings, store, fda):
    app = create_app(settings=settings, store=store, fda=fda, llm=None, use_default_llm=False)
    return TestClient(app)


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_index_served(client):
    assert "PharmAssist" in client.get("/").text


def test_chat_red_flag(client):
    r = client.post("/api/chat", json={"message": "I have chest pain"}).json()
    assert r["escalated"] is True and r["escalation"]["category"] == "CARDIAC"


def test_medication_crud_and_adherence(client):
    sid = client.post("/api/sessions", json={"locale": "US"}).json()["session_id"]
    assert client.post(f"/api/sessions/{sid}/medications",
                       json={"name": "Lisinopril", "dose": "10 mg", "times": ["08:00"]}).status_code == 201
    assert client.post(f"/api/sessions/{sid}/doses",
                       json={"medication_name": "lisinopril", "status": "taken"}).status_code == 201
    assert client.get(f"/api/sessions/{sid}/adherence").json()["overall_adherence_percent"] == 100.0
    assert client.post(f"/api/sessions/{sid}/medications",
                       json={"name": "X", "times": ["8am"]}).status_code == 422


def test_adverse_reaction_endpoint(client):
    r = client.get("/api/drug-label/lisinopril/adverse-reactions", params={"symptom": "cough"}).json()
    assert r["matched"] is True


def test_triage_endpoint(client):
    assert client.post("/api/triage", json={"message": "I fainted"}).json()["category"] == "LOSS_OF_CONSCIOUSNESS"


def test_unknown_session_404(client):
    assert client.get("/api/sessions/nope/history").status_code == 404
