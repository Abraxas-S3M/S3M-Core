"""SQLite persistence for generated health reports."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Iterator, List, Optional

from src.medical.reports.models import StoredReport


def _db_path(override: Optional[str] = None) -> str:
    if override:
        return override
    env = (os.environ.get("S3M_MEDX_REPORTS_DB") or "").strip()
    if env:
        return env
    parent = os.path.join("data", "medical", "reports")
    os.makedirs(parent, exist_ok=True)
    return os.path.join(parent, "store.db")


class ReportsStore:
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
            CREATE TABLE IF NOT EXISTS health_report (
                report_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                body TEXT NOT NULL
            );
            """
        )

    def save(self, report: StoredReport) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO health_report(report_id, kind, body) VALUES (?,?,?)",
                (report.report_id, report.kind.value, report.model_dump_json()),
            )

    def get(self, report_id: str) -> Optional[StoredReport]:
        row = self._conn.execute(
            "SELECT body FROM health_report WHERE report_id=?",
            (report_id,),
        ).fetchone()
        if row is None:
            return None
        return StoredReport.model_validate_json(row["body"])

    def list_by_kind(self, kind: str) -> List[StoredReport]:
        rows = self._conn.execute(
            "SELECT body FROM health_report WHERE kind=? ORDER BY report_id",
            (kind,),
        ).fetchall()
        return [StoredReport.model_validate_json(r["body"]) for r in rows]
