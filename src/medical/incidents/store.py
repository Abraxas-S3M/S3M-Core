"""SQLite store for security incidents."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional

from src.medical.incidents.models import SecurityIncident

_LOCK = threading.RLock()


def _db_path() -> str:
    override = (os.environ.get("S3M_MEDX_INCIDENTS_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/incidents")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "incidents.db")


@contextmanager
def _connect(path: str):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


class IncidentStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self._path = db_path or _db_path()

    def _init(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                incident_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL
            );
            """
        )

    def save(self, incident: SecurityIncident) -> None:
        payload = incident.model_dump(mode="json")
        with _LOCK:
            with _connect(self._path) as conn:
                self._init(conn)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO incidents (incident_id, payload_json) VALUES (?, ?)
                    """,
                    (incident.incident_id, json.dumps(payload, sort_keys=True)),
                )

    def get(self, incident_id: str) -> Optional[SecurityIncident]:
        with _LOCK:
            with _connect(self._path) as conn:
                self._init(conn)
                row = conn.execute(
                    "SELECT payload_json FROM incidents WHERE incident_id = ?", (incident_id,)
                ).fetchone()
        if row is None:
            return None
        data = json.loads(row["payload_json"])
        return SecurityIncident.model_validate(data)

    def list_all(self) -> List[SecurityIncident]:
        with _LOCK:
            with _connect(self._path) as conn:
                self._init(conn)
                rows = conn.execute("SELECT payload_json FROM incidents").fetchall()
        return [SecurityIncident.model_validate(json.loads(r["payload_json"])) for r in rows]
