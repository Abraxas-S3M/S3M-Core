"""SQLite persistence for reconciliation source snapshots and clinician-approved lists."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Any, Dict, Iterator, List, Optional

from src.medical.med_rec.models import CanonicalMedicationEntry


def _dumps(obj: object) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, default=str)


def _loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


def _db_path(override: Optional[str] = None) -> str:
    env = (os.environ.get("S3M_MEDX_MED_REC_DB") or "").strip()
    if override:
        return override
    if env:
        return env
    parent = os.path.join("data", "medical", "med_rec")
    os.makedirs(parent, exist_ok=True)
    return os.path.join(parent, "store.db")


class MedRecStore:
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
            CREATE TABLE IF NOT EXISTS source_snapshot (
                patient_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                body TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS canonical_medication (
                entry_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_canonical_patient ON canonical_medication(patient_id);
            CREATE TABLE IF NOT EXISTS reconcile_action_log (
                action_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

    def save_source_snapshot(self, *, tenant_id: str, patient_id: str, body: Dict[str, Any], updated_at: str) -> None:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO source_snapshot(patient_id, tenant_id, body, updated_at)
                VALUES (?,?,?,?)
                """,
                (patient_id, tenant_id, _dumps(body), updated_at),
            )

    def get_source_snapshot(self, *, patient_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT body FROM source_snapshot WHERE patient_id=?",
            (patient_id,),
        ).fetchone()
        if row is None:
            return None
        loaded = _loads(row["body"])
        return loaded if isinstance(loaded, dict) else None

    def list_canonical(self, patient_id: str) -> List[CanonicalMedicationEntry]:
        rows = self._conn.execute(
            "SELECT body FROM canonical_medication WHERE patient_id=? ORDER BY entry_id",
            (patient_id,),
        ).fetchall()
        out: List[CanonicalMedicationEntry] = []
        for row in rows:
            out.append(CanonicalMedicationEntry.model_validate_json(row["body"]))
        return out

    def save_canonical(self, entry: CanonicalMedicationEntry) -> None:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO canonical_medication(entry_id, patient_id, body)
                VALUES (?,?,?)
                """,
                (entry.entry_id, entry.patient_id, entry.model_dump_json()),
            )

    def delete_canonical(self, entry_id: str) -> bool:
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM canonical_medication WHERE entry_id=?", (entry_id,))
            return cur.rowcount > 0

    def append_action_log(self, *, action_id: str, patient_id: str, body: Dict[str, Any], created_at: str) -> None:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO reconcile_action_log(action_id, patient_id, body, created_at)
                VALUES (?,?,?,?)
                """,
                (action_id, patient_id, _dumps(body), created_at),
            )
