"""SQLite store for N-of-1 posterior personal-fit contributions per patient/route."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Iterator, Optional


def _db_path(override: Optional[str] = None) -> str:
    env = (os.environ.get("S3M_MEDX_PRECISION_OUTCOMES_DB") or "").strip()
    if override:
        return override
    if env:
        return env
    parent = os.path.join("data", "medical", "precision")
    os.makedirs(parent, exist_ok=True)
    return os.path.join(parent, "outcomes.db")


class PrecisionOutcomeStore:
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
            CREATE TABLE IF NOT EXISTS n_of_1_fit (
                patient_id TEXT NOT NULL,
                route_id TEXT NOT NULL,
                personal_fit REAL NOT NULL,
                prob_benefit REAL NOT NULL,
                n_pairs INTEGER NOT NULL,
                PRIMARY KEY (patient_id, route_id)
            );
            """
        )

    def save_fit(
        self,
        patient_id: str,
        route_id: str,
        *,
        personal_fit: float,
        prob_benefit: float,
        n_pairs: int,
    ) -> None:
        with self._tx():
            self._conn.execute(
                """
                INSERT OR REPLACE INTO n_of_1_fit(patient_id, route_id, personal_fit, prob_benefit, n_pairs)
                VALUES (?,?,?,?,?)
                """,
                (patient_id, route_id, personal_fit, prob_benefit, n_pairs),
            )

    def get_fit(self, patient_id: str, route_id: str) -> Optional[float]:
        row = self._conn.execute(
            "SELECT personal_fit FROM n_of_1_fit WHERE patient_id=? AND route_id=?",
            (patient_id, route_id),
        ).fetchone()
        if row is None:
            return None
        return float(row[0])
