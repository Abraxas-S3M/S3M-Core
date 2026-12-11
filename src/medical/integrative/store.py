"""SQLite store for integrative assessments (runtime path under data/medical/)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import List, Optional

from src.medical.integrative.score import IntegrativeAssessment


class IntegrativeStore:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = Path(db_path or "data/medical/integrative/store.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS assessments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    intervention_id TEXT NOT NULL,
                    patient_ref TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )
            conn.commit()

    def save_assessment(
        self,
        assessment: IntegrativeAssessment,
        *,
        patient_ref: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO assessments (intervention_id, patient_ref, payload) VALUES (?, ?, ?)",
                (
                    assessment.intervention_id,
                    patient_ref,
                    assessment.model_dump_json(),
                ),
            )
            conn.commit()

    def latest_for_patient(self, patient_ref: str) -> List[IntegrativeAssessment]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT payload FROM assessments
                WHERE patient_ref = ?
                ORDER BY id DESC
                LIMIT 50
                """,
                (patient_ref,),
            ).fetchall()
        out: List[IntegrativeAssessment] = []
        for row in rows:
            out.append(IntegrativeAssessment.model_validate_json(row["payload"]))
        return out


_STORE: Optional[IntegrativeStore] = None


def get_integrative_store() -> IntegrativeStore:
    global _STORE
    if _STORE is None:
        _STORE = IntegrativeStore()
    return _STORE


def reset_integrative_store_for_tests(db_path: str | None = None) -> None:
    global _STORE
    if db_path:
        _STORE = IntegrativeStore(db_path=db_path)
    else:
        _STORE = None
