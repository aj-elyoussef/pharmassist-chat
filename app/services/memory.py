"""SQLite persistence: conversational memory, medication schedules, dose logs,
escalation audit trail and an openFDA response cache."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id          TEXT PRIMARY KEY,
    locale      TEXT NOT NULL DEFAULT 'AU',
    escalated   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
CREATE TABLE IF NOT EXISTS medications (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    name_key      TEXT NOT NULL,
    dose          TEXT,
    times         TEXT NOT NULL DEFAULT '[]',
    instructions  TEXT,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    UNIQUE (session_id, name_key)
);
CREATE TABLE IF NOT EXISTS dose_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    medication_id   INTEGER NOT NULL REFERENCES medications(id) ON DELETE CASCADE,
    status          TEXT NOT NULL CHECK (status IN ('taken', 'missed', 'skipped')),
    scheduled_time  TEXT,
    logged_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS escalations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    category      TEXT NOT NULL,
    layer         TEXT NOT NULL,
    matched_text  TEXT,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fda_cache (
    cache_key   TEXT PRIMARY KEY,
    payload     TEXT NOT NULL,
    fetched_at  TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MemoryStore:
    """Thread-safe wrapper around a single SQLite connection."""

    def __init__(self, db_path: str = "pharmassist.db") -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _all(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def _one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    # ---- sessions -------------------------------------------------------
    def create_session(self, locale: str = "AU") -> str:
        session_id = uuid.uuid4().hex
        self._exec(
            "INSERT INTO sessions (id, locale, created_at) VALUES (?, ?, ?)",
            (session_id, locale.upper(), _now()),
        )
        return session_id

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM sessions WHERE id = ?", (session_id,))
        return dict(row) if row else None

    def ensure_session(self, session_id: str | None, locale: str = "AU") -> str:
        if session_id and self.get_session(session_id):
            return session_id
        return self.create_session(locale)

    # ---- messages -------------------------------------------------------
    def add_message(self, session_id: str, role: str, content: str) -> None:
        self._exec(
            "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (session_id, role, content, _now()),
        )

    def get_history(self, session_id: str, limit: int | None = None) -> list[dict[str, str]]:
        if limit:
            rows = self._all(
                "SELECT role, content, created_at FROM (SELECT * FROM messages WHERE session_id = ? "
                "ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
                (session_id, limit),
            )
        else:
            rows = self._all(
                "SELECT role, content, created_at FROM messages WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            )
        return [dict(r) for r in rows]

    # ---- medications ----------------------------------------------------
    def upsert_medication(
        self,
        session_id: str,
        name: str,
        dose: str | None = None,
        times: list[str] | None = None,
        instructions: str | None = None,
    ) -> dict[str, Any]:
        key = name.strip().lower()
        self._exec(
            """INSERT INTO medications (session_id, name, name_key, dose, times, instructions, active, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 1, ?)
               ON CONFLICT(session_id, name_key) DO UPDATE SET
                   name = excluded.name,
                   dose = COALESCE(excluded.dose, medications.dose),
                   times = excluded.times,
                   instructions = COALESCE(excluded.instructions, medications.instructions),
                   active = 1""",
            (session_id, name.strip(), key, dose, json.dumps(sorted(times or [])), instructions, _now()),
        )
        return self.get_medication(session_id, name)  # type: ignore[return-value]

    def get_medication(self, session_id: str, name: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT * FROM medications WHERE session_id = ? AND name_key = ?",
            (session_id, name.strip().lower()),
        )
        return self._med_row(row) if row else None

    def list_medications(self, session_id: str, active_only: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT * FROM medications WHERE session_id = ?"
        if active_only:
            sql += " AND active = 1"
        return [self._med_row(r) for r in self._all(sql + " ORDER BY name_key", (session_id,))]

    def deactivate_medication(self, session_id: str, name: str) -> bool:
        cur = self._exec(
            "UPDATE medications SET active = 0 WHERE session_id = ? AND name_key = ?",
            (session_id, name.strip().lower()),
        )
        return cur.rowcount > 0

    @staticmethod
    def _med_row(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["times"] = json.loads(data["times"] or "[]")
        data["active"] = bool(data["active"])
        data.pop("name_key", None)
        return data

    # ---- dose logs & adherence -----------------------------------------
    def log_dose(
        self, session_id: str, medication_id: int, status: str, scheduled_time: str | None = None,
        logged_at: str | None = None,
    ) -> dict[str, Any]:
        cur = self._exec(
            "INSERT INTO dose_logs (session_id, medication_id, status, scheduled_time, logged_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, medication_id, status, scheduled_time, logged_at or _now()),
        )
        return dict(self._one("SELECT * FROM dose_logs WHERE id = ?", (cur.lastrowid,)))  # type: ignore[arg-type]

    def recent_dose_logs(self, session_id: str, days: int = 7) -> list[dict[str, Any]]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        rows = self._all(
            """SELECT d.*, m.name AS medication FROM dose_logs d
               JOIN medications m ON m.id = d.medication_id
               WHERE d.session_id = ? AND d.logged_at >= ? ORDER BY d.logged_at DESC""",
            (session_id, since),
        )
        return [dict(r) for r in rows]

    def adherence_summary(self, session_id: str, days: int = 7) -> dict[str, Any]:
        """Adherence = doses logged as taken / doses expected in the window.

        Expected doses are counted from the later of the window start and the date the
        medication was added, so a medication added today is not penalised for last week.
        """
        now = datetime.now(timezone.utc)
        window_start = now - timedelta(days=days)
        logs = self.recent_dose_logs(session_id, days)
        per_med = []
        total_expected = total_taken = 0
        for med in self.list_medications(session_id):
            added = datetime.fromisoformat(med["created_at"])
            start = max(window_start, added)
            active_days = max(1, (now.date() - start.date()).days + 1)
            expected = len(med["times"]) * active_days if med["times"] else 0
            taken = sum(1 for l in logs if l["medication_id"] == med["id"] and l["status"] == "taken")
            missed = sum(1 for l in logs if l["medication_id"] == med["id"] and l["status"] != "taken")
            rate = round(min(1.0, taken / expected) * 100, 1) if expected else None
            per_med.append({
                "medication": med["name"], "expected": expected, "taken": taken,
                "missed_or_skipped": missed, "adherence_percent": rate,
            })
            total_expected += expected
            total_taken += min(taken, expected) if expected else 0
        overall = round(total_taken / total_expected * 100, 1) if total_expected else None
        return {"window_days": days, "overall_adherence_percent": overall, "medications": per_med}

    # ---- escalations ----------------------------------------------------
    def log_escalation(self, session_id: str, category: str, layer: str, matched_text: str | None) -> None:
        self._exec(
            "INSERT INTO escalations (session_id, category, layer, matched_text, created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, category, layer, matched_text, _now()),
        )
        self._exec("UPDATE sessions SET escalated = 1 WHERE id = ?", (session_id,))

    def list_escalations(self, session_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self._all(
            "SELECT category, layer, matched_text, created_at FROM escalations WHERE session_id = ? ORDER BY id",
            (session_id,),
        )]

    # ---- openFDA cache --------------------------------------------------
    def cache_get(self, key: str, ttl_hours: int) -> Any | None:
        row = self._one("SELECT payload, fetched_at FROM fda_cache WHERE cache_key = ?", (key,))
        if not row:
            return None
        age = datetime.now(timezone.utc) - datetime.fromisoformat(row["fetched_at"])
        if age > timedelta(hours=ttl_hours):
            return None
        return json.loads(row["payload"])

    def cache_set(self, key: str, payload: Any) -> None:
        self._exec(
            "INSERT OR REPLACE INTO fda_cache (cache_key, payload, fetched_at) VALUES (?, ?, ?)",
            (key, json.dumps(payload), _now()),
        )
