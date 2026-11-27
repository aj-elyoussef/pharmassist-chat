"""FastAPI application entry point.

Run locally:
    uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import Settings
from app.safety.red_flags import detect_red_flag
from app.schemas import ChatRequest, ChatResponse, DoseLogIn, MedicationIn, SessionCreate, SessionOut
from app.services.agent import PharmAssistAgent
from app.services.llm import make_llm
from app.services.memory import MemoryStore
from app.services.openfda import OpenFDAClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    settings: Settings | None = None,
    store: MemoryStore | None = None,
    fda: OpenFDAClient | None = None,
    llm=None,
    use_default_llm: bool = True,
) -> FastAPI:
    settings = settings or Settings()
    store = store or MemoryStore(settings.database_path)
    fda = fda or OpenFDAClient(
        base_url=settings.openfda_base_url,
        api_key=settings.openfda_api_key,
        timeout=settings.openfda_timeout,
        store=store,
        cache_ttl_hours=settings.openfda_cache_ttl_hours,
    )
    if llm is None and use_default_llm:
        llm = make_llm(settings)
    agent = PharmAssistAgent(settings, store, fda, llm)

    app = FastAPI(
        title="PharmAssist-Chat",
        version=__version__,
        description=(
            "Medication adherence & side-effect coach with openFDA label lookups and "
            "deterministic red-flag escalation. Not a medical device."
        ),
    )
    app.state.settings, app.state.store, app.state.agent = settings, store, agent

    def _require_session(session_id: str) -> dict:
        session = store.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        return session

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__, "llm_enabled": agent.llm is not None}

    @app.post("/api/sessions", response_model=SessionOut, status_code=201)
    def create_session(body: SessionCreate | None = None) -> SessionOut:
        locale = (body or SessionCreate()).locale
        return SessionOut(session_id=store.create_session(locale), locale=locale)

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(body: ChatRequest) -> ChatResponse:
        result = agent.handle_message(body.session_id, body.message)
        return ChatResponse(**result.__dict__)

    @app.get("/api/sessions/{session_id}/history")
    def history(session_id: str) -> dict:
        _require_session(session_id)
        return {"session_id": session_id, "messages": store.get_history(session_id)}

    @app.get("/api/sessions/{session_id}/medications")
    def list_meds(session_id: str) -> dict:
        _require_session(session_id)
        return {"medications": store.list_medications(session_id)}

    @app.post("/api/sessions/{session_id}/medications", status_code=201)
    def add_med(session_id: str, body: MedicationIn) -> dict:
        _require_session(session_id)
        return store.upsert_medication(session_id, body.name, body.dose, body.times, body.instructions)

    @app.delete("/api/sessions/{session_id}/medications/{name}")
    def remove_med(session_id: str, name: str) -> dict:
        _require_session(session_id)
        if not store.deactivate_medication(session_id, name):
            raise HTTPException(status_code=404, detail="Medication not found")
        return {"removed": name}

    @app.post("/api/sessions/{session_id}/doses", status_code=201)
    def log_dose(session_id: str, body: DoseLogIn) -> dict:
        _require_session(session_id)
        med = store.get_medication(session_id, body.medication_name)
        if not med:
            raise HTTPException(status_code=404, detail="Medication not in schedule")
        return store.log_dose(session_id, med["id"], body.status, body.scheduled_time)

    @app.get("/api/sessions/{session_id}/adherence")
    def adherence(session_id: str, days: int = Query(7, ge=1, le=90)) -> dict:
        _require_session(session_id)
        return store.adherence_summary(session_id, days)

    @app.get("/api/sessions/{session_id}/escalations")
    def escalations(session_id: str) -> dict:
        _require_session(session_id)
        return {"escalations": store.list_escalations(session_id)}

    @app.get("/api/drug-label/{drug}/adverse-reactions")
    def adverse_reactions(drug: str, symptom: str = Query(..., min_length=2, max_length=100)) -> dict:
        return fda.check_adverse_reaction(drug, symptom)

    @app.post("/api/triage")
    def triage(body: ChatRequest) -> dict:
        """Run only the deterministic red-flag layer (useful for testing and audits)."""
        flag = detect_red_flag(body.message)
        return {"red_flag": bool(flag), **(flag.__dict__ if flag else {})}

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
