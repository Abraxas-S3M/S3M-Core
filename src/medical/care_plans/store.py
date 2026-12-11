"""SQLite persistence for patient care plans (runtime under data/medical/care_plans/)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Iterator, List, Optional

from src.medical.care_plans.models import CarePlanRecord


def _db_path(override: Optional[str] = None) -> str:
    env = (os.environ.get("S3M_MEDX_CARE_PLANS_DB") or "").strip()
    if override:
        return override
    if env:
        return env
    parent = os.path.join("data", "medical", "care_plans")
    os.makedirs(parent, exist_ok=True)
    return os.path.join(parent, "store.db")


class CarePlansStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self._path = _db_path(db_path)
        self._lock = RLock()
        if self._path != ":memory:":
            parent = os.path.dirname(self._path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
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
            CREATE TABLE IF NOT EXISTS care_plan (
                care_plan_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_care_plan_patient ON care_plan(patient_id);
            """
        )

    def save(self, record: CarePlanRecord) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO care_plan(care_plan_id, patient_id, body) VALUES (?,?,?)",
                (record.care_plan_id, record.patient_id, record.model_dump_json()),
            )

    def get(self, care_plan_id: str) -> Optional[CarePlanRecord]:
        row = self._conn.execute(
            "SELECT body FROM care_plan WHERE care_plan_id=?",
            (care_plan_id,),
        ).fetchone()
        if row is None:
            return None
        return CarePlanRecord.model_validate_json(row["body"])

    def list_for_patient(self, patient_id: str) -> List[CarePlanRecord]:
        rows = self._conn.execute(
            "SELECT body FROM care_plan WHERE patient_id=? ORDER BY care_plan_id",
            (patient_id,),
        ).fetchall()
        return [CarePlanRecord.model_validate_json(r["body"]) for r in rows]
