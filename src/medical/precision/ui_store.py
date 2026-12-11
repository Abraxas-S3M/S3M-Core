"""SQLite store for clinician-approved patient precision summaries (MX-22)."""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_LOCK = threading.RLock()


def _db_path() -> str:
    override = (os.environ.get("S3M_MEDX_PRECISION_UI_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/precision")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "ui_release.db")


@contextmanager
def _connect():
    conn = sqlite3.connect(_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _init(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS patient_release (
            case_id TEXT PRIMARY KEY,
            approved INTEGER NOT NULL DEFAULT 0,
            approved_at TEXT,
            approved_by TEXT
        )
        """
    )


class PrecisionUiStore:
    """Persists synthetic release approvals — patient view fails closed without a row."""

    def is_patient_released(self, case_id: str) -> bool:
        with _LOCK:
            with _connect() as conn:
                _init(conn)
                row = conn.execute(
                    "SELECT approved FROM patient_release WHERE case_id = ?",
                    (case_id,),
                ).fetchone()
                return bool(row and row["approved"])

    def approve_patient_release(self, *, case_id: str, actor_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with _LOCK:
            with _connect() as conn:
                _init(conn)
                conn.execute(
                    """
                    INSERT INTO patient_release (case_id, approved, approved_at, approved_by)
                    VALUES (?, 1, ?, ?)
                    ON CONFLICT(case_id) DO UPDATE SET
                        approved = 1,
                        approved_at = excluded.approved_at,
                        approved_by = excluded.approved_by
                    """,
                    (case_id, now, actor_id),
                )

    def revoke_patient_release(self, case_id: str) -> None:
        with _LOCK:
            with _connect() as conn:
                _init(conn)
                conn.execute(
                    "UPDATE patient_release SET approved = 0 WHERE case_id = ?",
                    (case_id,),
                )


_STORE: Optional[PrecisionUiStore] = None


def get_precision_ui_store() -> PrecisionUiStore:
    global _STORE
    if _STORE is None:
        _STORE = PrecisionUiStore()
    return _STORE


def reset_precision_ui_store_cache() -> None:
    global _STORE
    _STORE = None
