"""SQLite persistence for patient-visible released rows and medication list (synthetic)."""

from __future__ import annotations

import json
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional


def resolve_me_db_path() -> str:
    env = (os.environ.get("S3M_MEDX_ME_DB") or "").strip()
    if env:
        return env
    data = Path(os.environ.get("S3M_MEDX_DATA_ROOT", "data/medical"))
    data.mkdir(parents=True, exist_ok=True)
    return str(data / "patient_me.db")


class PatientMeStore:
    def __init__(self, db_path: str) -> None:
        self._path = db_path
        self._migrate()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def _migrate(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS me_released_item (
                    item_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    released_at TEXT NOT NULL,
                    locale TEXT NOT NULL DEFAULT 'en',
                    summary TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS me_medication_line (
                    line_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    dose_text TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    source TEXT NOT NULL,
                    is_clinical_decision INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_me_released_patient ON me_released_item(patient_id);
                CREATE INDEX IF NOT EXISTS idx_me_meds_patient ON me_medication_line(patient_id);
                """
            )

    def replace_released_for_patient(
        self, *, tenant_id: str, patient_id: str, items: List[Dict[str, Any]]
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                "DELETE FROM me_released_item WHERE tenant_id=? AND patient_id=?;",
                (tenant_id, patient_id),
            )
            for row in items:
                conn.execute(
                    """
                    INSERT INTO me_released_item
                    (item_id, tenant_id, patient_id, kind, title, released_at, locale, summary, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        row["item_id"],
                        tenant_id,
                        patient_id,
                        row["kind"],
                        row["title"],
                        row["released_at"],
                        row.get("locale", "en"),
                        row.get("summary", ""),
                        json.dumps(row.get("payload") or {}, ensure_ascii=True),
                    ),
                )

    def list_released(
        self, *, tenant_id: str, patient_id: str, kind: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        sql = """
            SELECT item_id, kind, title, released_at, locale, summary
            FROM me_released_item
            WHERE tenant_id=? AND patient_id=?
        """
        params: list[Any] = [tenant_id, patient_id]
        if kind:
            sql += " AND kind=?;"
            params.append(kind)
        else:
            sql += " ORDER BY released_at DESC;"
        with self._conn() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def replace_medications_for_patient(
        self, *, tenant_id: str, patient_id: str, lines: List[Dict[str, Any]]
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                "DELETE FROM me_medication_line WHERE tenant_id=? AND patient_id=?;",
                (tenant_id, patient_id),
            )
            for line in lines:
                conn.execute(
                    """
                    INSERT INTO me_medication_line
                    (line_id, tenant_id, patient_id, display_name, dose_text, status, source, is_clinical_decision)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        line["line_id"],
                        tenant_id,
                        patient_id,
                        line["display_name"],
                        line.get("dose_text", ""),
                        line["status"],
                        line["source"],
                        1 if line.get("is_clinical_decision") else 0,
                    ),
                )

    def list_medications(self, *, tenant_id: str, patient_id: str) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT line_id, display_name, dose_text, status, source, is_clinical_decision
                FROM me_medication_line
                WHERE tenant_id=? AND patient_id=?
                ORDER BY display_name;
                """,
                (tenant_id, patient_id),
            ).fetchall()
        return [dict(r) for r in rows]


@lru_cache(maxsize=1)
def get_patient_me_store() -> PatientMeStore:
    return PatientMeStore(resolve_me_db_path())


def clear_patient_me_store_cache() -> None:
    get_patient_me_store.cache_clear()  # type: ignore[attr-defined]
