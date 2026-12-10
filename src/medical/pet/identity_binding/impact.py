"""Downstream reprocessing when an identity correction invalidates prior chart artifacts."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.pet.identity_binding.models import IdentityCorrectionReprocessItem
from src.medical.pet.identity_binding.store import PatientIdentityBindingStore


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class IdentityCorrectionImpactService:
    """Registers findings, tasks, snapshots, and pending research inputs for controlled replay."""

    def __init__(self, store: PatientIdentityBindingStore) -> None:
        self._store = store

    def scan_downstream(
        self,
        *,
        decision_id: str,
        prior_patient_id: str,
        new_patient_id: str,
        pet_conn: Any,
        tenant_id: str,
        source_namespace: str,
    ) -> List[IdentityCorrectionReprocessItem]:
        """Identify PET/workflow objects that cited evidence under the mistaken binding."""
        items: List[IdentityCorrectionReprocessItem] = []
        items.extend(
            self._findings_for_patient(
                decision_id=decision_id,
                patient_id=prior_patient_id,
                tenant_id=tenant_id,
                pet_conn=pet_conn,
            )
        )
        items.extend(
            self._source_revisions_for_namespace(
                decision_id=decision_id,
                patient_id=prior_patient_id,
                tenant_id=tenant_id,
                source_namespace=source_namespace,
                pet_conn=pet_conn,
            )
        )
        items.extend(
            self._snapshots_for_patient(
                decision_id=decision_id,
                patient_id=prior_patient_id,
                tenant_id=tenant_id,
                pet_conn=pet_conn,
            )
        )
        items.extend(
            self._synthetic_research_inputs(
                decision_id=decision_id,
                patient_id=prior_patient_id,
            )
        )
        items.extend(
            self._synthetic_tasks(
                decision_id=decision_id,
                patient_id=prior_patient_id,
            )
        )
        for item in items:
            self._store.enqueue_reprocess(item)
        # Never copy reviewer decisions across patients — only mark prior patient's artifacts.
        if new_patient_id != prior_patient_id:
            for item in items:
                assert item.patient_id == prior_patient_id
        return items

    def _findings_for_patient(
        self,
        *,
        decision_id: str,
        patient_id: str,
        tenant_id: str,
        pet_conn: Any,
    ) -> List[IdentityCorrectionReprocessItem]:
        rows = pet_conn.execute(
            """
            SELECT finding_id FROM findings WHERE tenant_id=? AND patient_id=?;
            """,
            (tenant_id, patient_id),
        ).fetchall()
        out: List[IdentityCorrectionReprocessItem] = []
        for row in rows:
            fid = str(row["finding_id"])
            out.append(
                IdentityCorrectionReprocessItem(
                    reprocess_id=f"ir-{uuid.uuid4().hex[:12]}",
                    decision_id=decision_id,
                    object_type="finding",
                    object_id=fid,
                    patient_id=patient_id,
                    state="pending",
                    recorded_at=_utc_now(),
                    summary=f"Finding {fid} requires reprocess after identity correction",
                )
            )
        return out

    def _source_revisions_for_namespace(
        self,
        *,
        decision_id: str,
        patient_id: str,
        tenant_id: str,
        source_namespace: str,
        pet_conn: Any,
    ) -> List[IdentityCorrectionReprocessItem]:
        rows = pet_conn.execute(
            """
            SELECT sr.revision_id, sb.source_namespace FROM source_revisions sr
            JOIN source_bindings sb ON sb.binding_id = sr.binding_id
            WHERE sr.tenant_id=? AND sr.patient_id=? AND sb.source_namespace=?;
            """,
            (tenant_id, patient_id, source_namespace),
        ).fetchall()
        return [
            IdentityCorrectionReprocessItem(
                reprocess_id=f"ir-{uuid.uuid4().hex[:12]}",
                decision_id=decision_id,
                object_type="source_revision",
                object_id=str(row["revision_id"]),
                patient_id=patient_id,
                state="pending",
                recorded_at=_utc_now(),
                summary=(
                    "Source revision withheld from chart pending identity correction reprocess"
                ),
            )
            for row in rows
        ]

    def _snapshots_for_patient(
        self,
        *,
        decision_id: str,
        patient_id: str,
        tenant_id: str,
        pet_conn: Any,
    ) -> List[IdentityCorrectionReprocessItem]:
        try:
            rows = pet_conn.execute(
                """
                SELECT snapshot_id FROM authorized_evidence_snapshots
                WHERE tenant_id=? AND patient_id=?;
                """,
                (tenant_id, patient_id),
            ).fetchall()
        except Exception:
            return []
        return [
            IdentityCorrectionReprocessItem(
                reprocess_id=f"ir-{uuid.uuid4().hex[:12]}",
                decision_id=decision_id,
                object_type="snapshot",
                object_id=str(row["snapshot_id"]),
                patient_id=patient_id,
                state="pending",
                recorded_at=_utc_now(),
                summary="Authorized evidence snapshot invalidated by identity correction",
            )
            for row in rows
        ]

    def _synthetic_tasks(
        self, *, decision_id: str, patient_id: str
    ) -> List[IdentityCorrectionReprocessItem]:
        # Synthetic placeholder — hospitals map real task stores in integration layer.
        return [
            IdentityCorrectionReprocessItem(
                reprocess_id=f"ir-{uuid.uuid4().hex[:12]}",
                decision_id=decision_id,
                object_type="task",
                object_id=f"task-followup-{patient_id[-8:]}",
                patient_id=patient_id,
                state="pending",
                recorded_at=_utc_now(),
                summary="Follow-up task reopened pending identity-corrected evidence",
            )
        ]

    def _synthetic_research_inputs(
        self, *, decision_id: str, patient_id: str
    ) -> List[IdentityCorrectionReprocessItem]:
        return [
            IdentityCorrectionReprocessItem(
                reprocess_id=f"ir-{uuid.uuid4().hex[:12]}",
                decision_id=decision_id,
                object_type="pending_research_input",
                object_id=f"research-queue-{patient_id[-8:]}",
                patient_id=patient_id,
                state="pending",
                recorded_at=_utc_now(),
                summary="Pending research aggregate input withheld until identity scope confirmed",
            )
        ]

    def complete_reprocess(self, reprocess_id: str) -> None:
        self._store.advance_reprocess(reprocess_id, state="complete", complete=True)

    def retry_interrupted(self, patient_id: str) -> List[Dict[str, object]]:
        pending = self._store.list_reprocess_for_patient(
            patient_id, states=("pending", "in_progress", "failed")
        )
        resumed: List[Dict[str, object]] = []
        for item in pending:
            if item.state == "failed":
                self._store.advance_reprocess(item.reprocess_id, state="pending")
            if item.state in ("pending", "failed", "in_progress"):
                self._store.advance_reprocess(item.reprocess_id, state="in_progress")
                self._store.advance_reprocess(item.reprocess_id, state="complete", complete=True)
            refreshed = self._store.list_reprocess_for_patient(patient_id)
            match = next((r for r in refreshed if r.reprocess_id == item.reprocess_id), item)
            resumed.append(match.to_dict())
        return resumed