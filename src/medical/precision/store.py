"""SQLite persistence for scored treatment routes (runtime under data/medical/precision/)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Iterator, Optional

from src.medical.precision.models import RouteExplanationResponse


def _db_path(override: Optional[str] = None) -> str:
    env = (os.environ.get("S3M_MEDX_PRECISION_SCORES_DB") or "").strip()
    if override:
        return override
    if env:
        return env
    parent = os.path.join("data", "medical", "precision")
    os.makedirs(parent, exist_ok=True)
    return os.path.join(parent, "scores.db")


class PrecisionScoreStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self._path = _db_path(db_path)
        self._lock = RLock()
        if self._path != ":memory:":
            os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        with self._lock:
            self._migrate()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn
            self._conn.commit()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS route_score (
                score_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_route_score_patient ON route_score(patient_id);
            """
        )

    def save(self, record: RouteExplanationResponse) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO route_score(score_id, patient_id, body) VALUES (?,?,?)",
                (record.score_id, record.patient_id, record.model_dump_json()),
            )

    def get(self, score_id: str) -> Optional[RouteExplanationResponse]:
        row = self._conn.execute(
            "SELECT body FROM route_score WHERE score_id=?",
            (score_id,),
        ).fetchone()
        if row is None:
            return None
        return RouteExplanationResponse.model_validate_json(row[0])
