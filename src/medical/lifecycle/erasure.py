"""GDPR/PDPL erasure and restriction workflow — honours clinical retention and legal hold."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import List, Optional

from src.medical.lifecycle.legal_hold import LegalHoldService
from src.medical.lifecycle.retention import RetentionEngine, load_retention_rules
from src.medical.platform_hooks import append_audit


class ErasureOutcome(str, Enum):
    DELETED = "deleted"
    RESTRICTED = "restricted_processing"
    BLOCKED_HOLD = "blocked_legal_hold"
    BLOCKED_RETENTION = "blocked_clinical_retention"


@dataclass(frozen=True)
class ErasureRequest:
    request_id: str
    tenant_id: str
    patient_id: str
    requested_by: str
    status: str
    outcome: Optional[str]
    explanation: str
    created_at: str
    resolved_at: Optional[str] = None


def _utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _db_path() -> Path:
    parent = Path("data/medical/lifecycle")
    parent.mkdir(parents=True, exist_ok=True)
    return parent / "erasure_requests.db"


class ErasureWorkflowService:
    """Processes synthetic erasure/restriction requests without bypassing medical-record duties."""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        hold_service: Optional[LegalHoldService] = None,
        retention: Optional[RetentionEngine] = None,
    ) -> None:
        self._path = Path(db_path) if db_path else _db_path()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._holds = hold_service or LegalHoldService()
        self._retention = retention or RetentionEngine(hold_service=self._holds)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS erasure_requests (
                    request_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    requested_by TEXT NOT NULL,
                    status TEXT NOT NULL,
                    outcome TEXT,
                    explanation TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE TABLE IF NOT EXISTS processing_restrictions (
                    tenant_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, patient_id)
                );
                """
            )

    def submit_request(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        requested_by: str,
    ) -> ErasureRequest:
        request_id = f"erasure-{uuid.uuid4().hex[:12]}"
        created = _utc_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO erasure_requests
                (request_id, tenant_id, patient_id, requested_by, status, outcome, explanation, created_at)
                VALUES (?, ?, ?, ?, 'open', NULL, 'pending review', ?)
                """,
                (request_id, tenant_id, patient_id, requested_by, created),
            )
        append_audit(
            "lifecycle",
            "erasure_requested",
            {"request_id": request_id, "tenant_id": tenant_id, "patient_id": patient_id},
        )
        return ErasureRequest(
            request_id=request_id,
            tenant_id=tenant_id,
            patient_id=patient_id,
            requested_by=requested_by,
            status="open",
            outcome=None,
            explanation="pending review",
            created_at=created,
        )

    def resolve_request(self, request_id: str) -> ErasureRequest:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM erasure_requests WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                raise KeyError(request_id)
            tenant_id = str(row["tenant_id"])
            patient_id = str(row["patient_id"])

            if self._holds.is_held(tenant_id=tenant_id, patient_id=patient_id, case_id=None):
                outcome = ErasureOutcome.BLOCKED_HOLD.value
                explanation = (
                    "Legal hold active — erasure deferred; processing restricted except hold custodians."
                )
            else:
                clinical_rules = load_retention_rules()
                clinical = clinical_rules.get("clinical_record_min")
                if clinical and clinical.min_retention_days:
                    outcome = ErasureOutcome.RESTRICTED.value
                    explanation = (
                        "Clinical-record retention duty applies — records restricted, not deleted. "
                        "confirm_with_counsel retention schedule governs eventual purge."
                    )
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO processing_restrictions
                        (tenant_id, patient_id, active, reason, created_at)
                        VALUES (?, ?, 1, ?, ?)
                        """,
                        (tenant_id, patient_id, explanation, _utc_iso()),
                    )
                else:
                    outcome = ErasureOutcome.DELETED.value
                    explanation = "Synthetic sandbox — no clinical retention rule loaded; marked deleted."

            resolved = _utc_iso()
            conn.execute(
                """
                UPDATE erasure_requests
                SET status = 'resolved', outcome = ?, explanation = ?, resolved_at = ?
                WHERE request_id = ?
                """,
                (outcome, explanation, resolved, request_id),
            )

        append_audit(
            "lifecycle",
            "erasure_resolved",
            {
                "request_id": request_id,
                "outcome": outcome,
                "explanation": explanation,
            },
        )
        return ErasureRequest(
            request_id=request_id,
            tenant_id=tenant_id,
            patient_id=patient_id,
            requested_by=str(row["requested_by"]),
            status="resolved",
            outcome=outcome,
            explanation=explanation,
            created_at=str(row["created_at"]),
            resolved_at=resolved,
        )

    def is_processing_restricted(self, *, tenant_id: str, patient_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT active FROM processing_restrictions
                WHERE tenant_id = ? AND patient_id = ?
                """,
                (tenant_id, patient_id),
            ).fetchone()
        return bool(row and row["active"])

    def list_requests(self, *, tenant_id: str) -> List[ErasureRequest]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM erasure_requests WHERE tenant_id = ? ORDER BY created_at DESC",
                (tenant_id,),
            ).fetchall()
        return [
            ErasureRequest(
                request_id=str(r["request_id"]),
                tenant_id=str(r["tenant_id"]),
                patient_id=str(r["patient_id"]),
                requested_by=str(r["requested_by"]),
                status=str(r["status"]),
                outcome=r["outcome"],
                explanation=str(r["explanation"]),
                created_at=str(r["created_at"]),
                resolved_at=r["resolved_at"],
            )
            for r in rows
        ]
