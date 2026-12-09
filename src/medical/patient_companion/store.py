"""SQLite persistence for patient contributions — immutable revisions, idempotent client_request_id."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PatientContributionStore:
    def connection(self):
        migrate_schema()
        return get_medx_workflow_connection()

    def get_by_client_request(
        self, *, tenant_id: str, actor_id: str, client_request_id: str
    ) -> Optional[dict[str, Any]]:
        row = self.connection().execute(
            """
            SELECT r.*, c.contribution_type AS root_type
            FROM patient_contribution_revision r
            JOIN patient_contribution c ON c.contribution_id = r.contribution_id
            WHERE r.tenant_id=? AND r.actor_id=? AND r.client_request_id=?;
            """,
            (tenant_id, actor_id, client_request_id),
        ).fetchone()
        return dict(row) if row else None

    def latest_revision(self, *, contribution_id: str) -> Optional[dict[str, Any]]:
        row = self.connection().execute(
            """
            SELECT * FROM patient_contribution_revision
            WHERE contribution_id=?
            ORDER BY revision_number DESC LIMIT 1;
            """,
            (contribution_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_for_patient(self, *, tenant_id: str, patient_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.connection().execute(
            """
            SELECT r.* FROM patient_contribution_revision r
            WHERE r.tenant_id=? AND r.patient_id=?
            ORDER BY r.submitted_at DESC
            LIMIT ?;
            """,
            (tenant_id, patient_id, limit),
        ).fetchall()
        return [self._public_revision(dict(r)) for r in rows]

    def revision_history(self, *, contribution_id: str) -> list[dict[str, Any]]:
        rows = self.connection().execute(
            """
            SELECT * FROM patient_contribution_revision
            WHERE contribution_id=?
            ORDER BY revision_number ASC;
            """,
            (contribution_id,),
        ).fetchall()
        return [self._public_revision(dict(r)) for r in rows]

    def append_revision(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        actor_id: str,
        contribution_id: Optional[str],
        contribution_type: str,
        client_request_id: str,
        occurred_at: str,
        stated_source: str,
        device_label: Optional[str],
        payload: dict[str, Any],
        submission_status: str,
        review_status: str,
        targets_contribution_id: Optional[str],
        pet_revision_id: Optional[str],
        validation_errors: list[str],
    ) -> dict[str, Any]:
        conn = self.connection()
        cid = contribution_id or str(uuid.uuid4())
        if contribution_id is None:
            conn.execute(
                """
                INSERT INTO patient_contribution
                    (contribution_id, tenant_id, patient_id, actor_id, contribution_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (cid, tenant_id, patient_id, actor_id, contribution_type, _utc_now()),
            )
        prev = self.latest_revision(contribution_id=cid)
        rev_num = 1 if prev is None else int(prev["revision_number"]) + 1
        revision_id = str(uuid.uuid4())
        submitted_at = _utc_now()
        conn.execute(
            """
            INSERT INTO patient_contribution_revision (
                revision_id, contribution_id, tenant_id, patient_id, actor_id, revision_number,
                client_request_id, contribution_type, occurred_at, submitted_at, stated_source,
                device_label, payload_json, submission_status, review_status,
                targets_contribution_id, pet_revision_id, validation_errors_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                revision_id,
                cid,
                tenant_id,
                patient_id,
                actor_id,
                rev_num,
                client_request_id,
                contribution_type,
                occurred_at,
                submitted_at,
                stated_source,
                device_label,
                json.dumps(payload, ensure_ascii=True, sort_keys=True),
                submission_status,
                review_status,
                targets_contribution_id,
                pet_revision_id,
                json.dumps(validation_errors, ensure_ascii=True),
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM patient_contribution_revision WHERE revision_id=?;",
            (revision_id,),
        ).fetchone()
        return self._public_revision(dict(row))

    def record_review(
        self,
        *,
        revision_id: str,
        tenant_id: str,
        clinician_actor_id: str,
        decision: str,
        reason: str,
        verify_for_calculation: bool,
    ) -> dict[str, Any]:
        conn = self.connection()
        review_id = str(uuid.uuid4())
        reviewed_at = _utc_now()
        conn.execute(
            """
            INSERT INTO patient_contribution_review (
                review_id, revision_id, tenant_id, clinician_actor_id,
                decision, reason, reviewed_at, verify_for_calculation
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                review_id,
                revision_id,
                tenant_id,
                clinician_actor_id,
                decision,
                reason,
                reviewed_at,
                1 if verify_for_calculation else 0,
            ),
        )
        review_status = decision if decision != "discrepancy_noted" else "discrepancy_noted"
        conn.execute(
            """
            UPDATE patient_contribution_revision
            SET review_status=?
            WHERE revision_id=? AND tenant_id=?;
            """,
            (review_status, revision_id, tenant_id),
        )
        conn.commit()
        return {
            "review_id": review_id,
            "revision_id": revision_id,
            "decision": decision,
            "reviewed_at": reviewed_at,
            "verify_for_calculation": verify_for_calculation,
        }

    def get_revision(self, *, tenant_id: str, revision_id: str) -> Optional[dict[str, Any]]:
        row = self.connection().execute(
            "SELECT * FROM patient_contribution_revision WHERE tenant_id=? AND revision_id=?;",
            (tenant_id, revision_id),
        ).fetchone()
        return self._public_revision(dict(row)) if row else None

    def reviews_for_revision(self, *, revision_id: str) -> list[dict[str, Any]]:
        rows = self.connection().execute(
            """
            SELECT * FROM patient_contribution_review
            WHERE revision_id=? ORDER BY reviewed_at ASC;
            """,
            (revision_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def _public_revision(self, row: dict[str, Any]) -> dict[str, Any]:
        payload = json.loads(str(row.get("payload_json") or "{}"))
        errors = json.loads(str(row.get("validation_errors_json") or "[]"))
        return {
            "contribution_id": row["contribution_id"],
            "revision_id": row["revision_id"],
            "revision_number": row["revision_number"],
            "contribution_type": row["contribution_type"],
            "occurred_at": row["occurred_at"],
            "submitted_at": row["submitted_at"],
            "stated_source": row["stated_source"],
            "device_label": row.get("device_label"),
            "payload": payload,
            "submission_status": row["submission_status"],
            "review_status": row["review_status"],
            "targets_contribution_id": row.get("targets_contribution_id"),
            "pet_revision_id": row.get("pet_revision_id"),
            "validation_errors": errors,
            "client_request_id": row["client_request_id"],
            "patient_id": row["patient_id"],
            "synthetic_label": "SYNTHETIC — patient-reported evidence",
        }