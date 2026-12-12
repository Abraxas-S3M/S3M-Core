"""SQLite disclosure ledger — six-year patient reports."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from src.medical.disclosure_accounting.models import DisclosureRecord

_LOCK = threading.RLock()


def _db_path() -> str:
    override = (os.environ.get("S3M_MEDX_DISCLOSURES_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/disclosures")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "ledger.db")


@contextmanager
def _connect(path: str):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


class DisclosureStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self._path = db_path or _db_path()

    def _init(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS disclosures (
                disclosure_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                patient_ref TEXT NOT NULL,
                disclosed_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_disclosures_patient
                ON disclosures (tenant_id, patient_ref, disclosed_at);
            """
        )

    def append(self, record: DisclosureRecord) -> None:
        payload = record.model_dump(mode="json")
        with _LOCK:
            with _connect(self._path) as conn:
                self._init(conn)
                conn.execute(
                    """
                    INSERT INTO disclosures
                        (disclosure_id, tenant_id, patient_ref, disclosed_at, payload_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        record.disclosure_id,
                        record.tenant_id,
                        record.patient_ref,
                        record.disclosed_at,
                        json.dumps(payload, sort_keys=True),
                    ),
                )

    def list_for_patient(
        self,
        *,
        tenant_id: str,
        patient_ref: str,
        since: datetime,
    ) -> List[DisclosureRecord]:
        with _LOCK:
            with _connect(self._path) as conn:
                self._init(conn)
                rows = conn.execute(
                    """
                    SELECT payload_json FROM disclosures
                    WHERE tenant_id = ? AND patient_ref = ? AND disclosed_at >= ?
                    ORDER BY disclosed_at DESC
                    """,
                    (tenant_id, patient_ref, since.isoformat()),
                ).fetchall()
        out: List[DisclosureRecord] = []
        for row in rows:
            out.append(DisclosureRecord.model_validate(json.loads(row["payload_json"])))
        return out


def six_year_window_start(now: Optional[datetime] = None) -> datetime:
    anchor = now or datetime.now(timezone.utc)
    return anchor - timedelta(days=365 * 6)
