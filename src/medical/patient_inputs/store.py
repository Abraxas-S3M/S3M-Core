"""SQLite persistence for patient-reported inputs (runtime under data/medical/patient_inputs/)."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Iterator, List, Optional

from src.medical.patient_inputs.models import CareTeamRiskTask, EntryProvenance, PatientInputRecord


def _dumps(obj: object) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, default=str)


def _loads(raw: Optional[str]) -> dict:
    if not raw:
        return {}
    return json.loads(raw)


class PatientInputsStore:
    def __init__(self, db_path: str = ":memory:") -> None:
        self._path = db_path
        self._lock = RLock()
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._migrate()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn
            self._conn.commit()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS patient_input_entry (
                entry_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                input_type TEXT NOT NULL,
                body TEXT NOT NULL,
                provenance TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_patient_input_patient
                ON patient_input_entry(patient_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS care_team_risk_task (
                task_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL
            );
            """
        )

    def save_entry(self, record: PatientInputRecord) -> None:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO patient_input_entry
                (entry_id, tenant_id, patient_id, input_type, body, provenance, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.entry_id,
                    record.tenant_id,
                    record.patient_id,
                    record.input_type,
                    _dumps(record.body),
                    _dumps(record.provenance.model_dump()),
                    record.created_at,
                ),
            )

    def list_for_patient(self, *, tenant_id: str, patient_id: str) -> List[PatientInputRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM patient_input_entry
                WHERE tenant_id=? AND patient_id=?
                ORDER BY created_at DESC
                """,
                (tenant_id, patient_id),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def save_risk_task(self, task: CareTeamRiskTask) -> None:
        with self._tx() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO care_team_risk_task (task_id, patient_id, body) VALUES (?, ?, ?)",
                (task.task_id, task.patient_id, _dumps(task.model_dump())),
            )

    def list_risk_tasks(self, *, patient_id: str) -> List[CareTeamRiskTask]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT body FROM care_team_risk_task WHERE patient_id=? ORDER BY task_id DESC",
                (patient_id,),
            ).fetchall()
        out: List[CareTeamRiskTask] = []
        for row in rows:
            data = _loads(row["body"])
            out.append(CareTeamRiskTask.model_validate(data))
        return out

    def _row_to_record(self, row: sqlite3.Row) -> PatientInputRecord:
        body = _loads(row["body"])
        prov = EntryProvenance.model_validate(_loads(row["provenance"]))
        return PatientInputRecord(
            entry_id=row["entry_id"],
            tenant_id=row["tenant_id"],
            patient_id=row["patient_id"],
            input_type=row["input_type"],
            provenance=prov,
            body=body,
            created_at=row["created_at"],
        )
