"""SQLite persistence for synthetic patient companion threads (Prompt 23)."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def companion_db_path() -> str:
    raw = (os.environ.get("S3M_MEDX_COMPANION_DB") or "").strip()
    if raw:
        return raw
    return str(Path("data/medx_pilot_rehearsal/local/patient_companion.db"))


@dataclass
class CompanionRequest:
    request_id: str
    patient_id: str
    thread_id: str
    kind: str
    prompt: str
    status: str
    requested_at: str


class PatientCompanionStore:
    SCHEMA_VERSION = 1

    def __init__(self, path: Optional[str] = None) -> None:
        self._path = path or companion_db_path()
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._migrate()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS companion_requests (
                request_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                prompt TEXT NOT NULL,
                status TEXT NOT NULL,
                requested_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS companion_responses (
                response_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                body TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                synthetic_label TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS companion_reviews (
                review_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                clinician_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                reviewed_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def reset_all(self) -> None:
        self._conn.executescript(
            """
            DELETE FROM companion_reviews;
            DELETE FROM companion_responses;
            DELETE FROM companion_requests;
            """
        )
        self._conn.commit()

    def create_request(
        self,
        *,
        request_id: str,
        patient_id: str,
        thread_id: str,
        kind: str,
        prompt: str,
    ) -> CompanionRequest:
        when = _utc_now()
        self._conn.execute(
            """
            INSERT INTO companion_requests (request_id, patient_id, thread_id, kind, prompt, status, requested_at)
            VALUES (?, ?, ?, ?, ?, 'open', ?)
            """,
            (request_id, patient_id, thread_id, kind, prompt, when),
        )
        self._conn.commit()
        return CompanionRequest(request_id, patient_id, thread_id, kind, prompt, "open", when)

    def capture_response(self, *, response_id: str, request_id: str, body: str) -> Dict[str, Any]:
        when = _utc_now()
        self._conn.execute(
            """
            INSERT INTO companion_responses (response_id, request_id, body, captured_at, synthetic_label)
            VALUES (?, ?, ?, ?, 'SYNTHETIC_PATIENT_COMPANION_RESPONSE')
            """,
            (response_id, request_id, body, when),
        )
        self._conn.execute(
            "UPDATE companion_requests SET status = 'responded' WHERE request_id = ?",
            (request_id,),
        )
        self._conn.commit()
        return {"response_id": response_id, "request_id": request_id, "captured_at": when, "body": body}

    def submit_clinician_review(
        self, *, review_id: str, request_id: str, clinician_id: str, decision: str
    ) -> Dict[str, Any]:
        when = _utc_now()
        self._conn.execute(
            """
            INSERT INTO companion_reviews (review_id, request_id, clinician_id, decision, reviewed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (review_id, request_id, clinician_id, decision, when),
        )
        self._conn.execute(
            "UPDATE companion_requests SET status = 'reviewed' WHERE request_id = ?",
            (request_id,),
        )
        self._conn.commit()
        return {
            "review_id": review_id,
            "request_id": request_id,
            "clinician_id": clinician_id,
            "decision": decision,
            "reviewed_at": when,
        }

    def follow_up_state(self, *, thread_id: str) -> Dict[str, Any]:
        req = self._conn.execute(
            "SELECT * FROM companion_requests WHERE thread_id = ? ORDER BY requested_at DESC LIMIT 1",
            (thread_id,),
        ).fetchone()
        if req is None:
            return {"thread_id": thread_id, "status": "empty"}
        response = self._conn.execute(
            "SELECT * FROM companion_responses WHERE request_id = ? ORDER BY captured_at DESC LIMIT 1",
            (req["request_id"],),
        ).fetchone()
        review = self._conn.execute(
            "SELECT * FROM companion_reviews WHERE request_id = ? ORDER BY reviewed_at DESC LIMIT 1",
            (req["request_id"],),
        ).fetchone()
        return {
            "thread_id": thread_id,
            "request": dict(req),
            "latest_response": dict(response) if response else None,
            "latest_review": dict(review) if review else None,
            "follow_up_status": req["status"],
        }

    def export_snapshot(self) -> Dict[str, Any]:
        requests = [dict(r) for r in self._conn.execute("SELECT * FROM companion_requests")]
        responses = [dict(r) for r in self._conn.execute("SELECT * FROM companion_responses")]
        reviews = [dict(r) for r in self._conn.execute("SELECT * FROM companion_reviews")]
        return {"requests": requests, "responses": responses, "reviews": reviews}


@lru_cache(maxsize=1)
def get_companion_store() -> PatientCompanionStore:
    return PatientCompanionStore()


def clear_companion_store_cache() -> None:
    get_companion_store.cache_clear()  # type: ignore[attr-defined]