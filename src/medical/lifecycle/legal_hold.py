"""Legal hold — block purge and document custodian actions on the audit chain."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional

from src.medical.platform_hooks import append_audit


def _utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _default_db() -> Path:
    parent = Path("data/medical/lifecycle")
    parent.mkdir(parents=True, exist_ok=True)
    return parent / "legal_holds.db"


@dataclass(frozen=True)
class LegalHoldRecord:
    hold_id: str
    tenant_id: str
    patient_id: Optional[str]
    case_id: Optional[str]
    reason: str
    active: bool
    created_at: str
    released_at: Optional[str] = None


class LegalHoldService:
    """SQLite-backed legal holds for synthetic multi-tenant MEDX pilots."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._path = Path(db_path) if db_path else _default_db()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS legal_holds (
                    hold_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    patient_id TEXT,
                    case_id TEXT,
                    reason TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    released_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_legal_holds_scope
                    ON legal_holds (tenant_id, patient_id, case_id, active);
                """
            )

    def place_hold(
        self,
        *,
        tenant_id: str,
        reason: str,
        patient_id: Optional[str] = None,
        case_id: Optional[str] = None,
        actor_id: str = "synthetic-custodian",
    ) -> LegalHoldRecord:
        hold_id = f"hold-{uuid.uuid4().hex[:12]}"
        created = _utc_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO legal_holds (hold_id, tenant_id, patient_id, case_id, reason, active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (hold_id, tenant_id, patient_id, case_id, reason, created),
            )
        record = LegalHoldRecord(
            hold_id=hold_id,
            tenant_id=tenant_id,
            patient_id=patient_id,
            case_id=case_id,
            reason=reason,
            active=True,
            created_at=created,
        )
        append_audit(
            "lifecycle",
            "legal_hold_placed",
            {
                "hold_id": hold_id,
                "tenant_id": tenant_id,
                "patient_id": patient_id,
                "case_id": case_id,
                "actor_id": actor_id,
            },
        )
        return record

    def release_hold(self, hold_id: str, *, actor_id: str = "synthetic-custodian") -> LegalHoldRecord:
        released = _utc_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM legal_holds WHERE hold_id = ?",
                (hold_id,),
            ).fetchone()
            if row is None:
                raise KeyError(hold_id)
            conn.execute(
                "UPDATE legal_holds SET active = 0, released_at = ? WHERE hold_id = ?",
                (released, hold_id),
            )
        record = LegalHoldRecord(
            hold_id=hold_id,
            tenant_id=str(row["tenant_id"]),
            patient_id=row["patient_id"],
            case_id=row["case_id"],
            reason=str(row["reason"]),
            active=False,
            created_at=str(row["created_at"]),
            released_at=released,
        )
        append_audit(
            "lifecycle",
            "legal_hold_released",
            {"hold_id": hold_id, "actor_id": actor_id},
        )
        return record

    def list_active(self, *, tenant_id: Optional[str] = None) -> List[LegalHoldRecord]:
        query = "SELECT * FROM legal_holds WHERE active = 1"
        params: List[Any] = []
        if tenant_id:
            query += " AND tenant_id = ?"
            params.append(tenant_id)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            LegalHoldRecord(
                hold_id=str(r["hold_id"]),
                tenant_id=str(r["tenant_id"]),
                patient_id=r["patient_id"],
                case_id=r["case_id"],
                reason=str(r["reason"]),
                active=bool(r["active"]),
                created_at=str(r["created_at"]),
                released_at=r["released_at"],
            )
            for r in rows
        ]

    def is_held(
        self,
        *,
        tenant_id: Optional[str],
        patient_id: Optional[str],
        case_id: Optional[str],
    ) -> bool:
        if not tenant_id:
            return False
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM legal_holds
                WHERE active = 1 AND tenant_id = ?
                  AND (patient_id IS NULL OR patient_id = ?)
                  AND (case_id IS NULL OR case_id = ?)
                LIMIT 1
                """,
                (tenant_id, patient_id, case_id),
            ).fetchone()
        return row is not None
