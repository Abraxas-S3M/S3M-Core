"""Gated MEDX evidence arbitration — draft comparisons and authorized disclosure records."""

from __future__ import annotations

import json
import uuid
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set

from fastapi import HTTPException

from src.medical.handoff.arbitration_engine import arbitrate_batch
from src.medical.handoff.claim_types import ArbitrationDisclosureState, StructuredClaim
from src.medical.handoff.validated_output import ValidatedSpecialistOutput
from src.medical.persistence.store import MedxPersistenceStore, get_medx_store
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _utc_now() -> str:
    from src.medical.persistence.store import _utc_now as store_now

    return store_now()


class EvidenceArbitrationService:
    def __init__(self, store: Optional[MedxPersistenceStore] = None) -> None:
        self._store = store or get_medx_store()

    def register_batch(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        batch_id: str,
        checkpoint: str,
        outputs: List[ValidatedSpecialistOutput],
        snapshot_revision_keys: List[str],
        task_required_subjects: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if not outputs:
            raise ValueError("outputs_required")
        for out in outputs:
            if out.tenant_id != tenant_id or out.patient_id != patient_id:
                raise ValueError("tenant_or_patient_mismatch")
            if not out.validation_passed:
                raise ValueError(f"output_not_validated:{out.output_id}")
        claims: List[StructuredClaim] = []
        for out in outputs:
            claims.extend(out.structured_claims)
        with self._store.transaction() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO arbitration_batches (
                    batch_id, tenant_id, patient_id, checkpoint, snapshot_keys_json,
                    task_subjects_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    batch_id,
                    tenant_id,
                    patient_id,
                    checkpoint,
                    json.dumps(sorted(snapshot_revision_keys)),
                    json.dumps(sorted(task_required_subjects or [])),
                    _utc_now(),
                ),
            )
            for out in outputs:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO specialist_validated_outputs (
                        output_id, batch_id, tenant_id, patient_id, producer_id,
                        producer_version, payload_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        out.output_id,
                        batch_id,
                        tenant_id,
                        patient_id,
                        out.producer_id,
                        out.producer_version,
                        json.dumps(out.to_dict(), sort_keys=True),
                        _utc_now(),
                    ),
                )
        return {
            "batch_id": batch_id,
            "outputs_registered": len(outputs),
            "claim_count": len(claims),
            "checkpoint": checkpoint,
        }

    def run_arbitration(self, *, tenant_id: str, patient_id: str, batch_id: str) -> Dict[str, Any]:
        batch = self._store.get_arbitration_batch(batch_id)
        if batch is None or batch["tenant_id"] != tenant_id or batch["patient_id"] != patient_id:
            raise ValueError("batch_not_found")
        outputs = self._store.list_validated_outputs(batch_id)
        claims: List[StructuredClaim] = []
        for row in outputs:
            payload = json.loads(row["payload_json"])
            for raw in payload.get("structured_claims") or []:
                claims.append(StructuredClaim.from_dict(raw))
        snapshot_keys = set(json.loads(batch["snapshot_keys_json"]))
        task_subjects = set(json.loads(batch["task_subjects_json"]))
        candidates = arbitrate_batch(
            batch_id=batch_id,
            claims=claims,
            checkpoint=str(batch["checkpoint"]),
            snapshot_revision_keys=snapshot_keys,
            task_required_subjects=task_subjects,
        )
        inserted = 0
        with self._store.transaction() as conn:
            for cand in candidates:
                row_id = self._store.upsert_arbitration_comparison(
                    conn,
                    comparison_id=cand.comparison_id,
                    batch_id=batch_id,
                    tenant_id=tenant_id,
                    patient_id=patient_id,
                    status=ArbitrationDisclosureState.DRAFT.value,
                    payload=cand.to_dict(),
                )
                if row_id:
                    inserted += 1
        return {
            "batch_id": batch_id,
            "comparisons_materialized": len(candidates),
            "comparisons_upserted": inserted,
            "disclosure_state": ArbitrationDisclosureState.DRAFT.value,
        }

    def authorize_comparison(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        comparison_id: str,
    ) -> Dict[str, Any]:
        if not principal.has_capability(MedxCapability.REVIEW):
            raise HTTPException(status_code=403, detail="MEDX review capability required")
        row = self._store.get_arbitration_comparison(comparison_id)
        if row is None:
            raise HTTPException(status_code=404, detail="comparison_not_found")
        if row["tenant_id"] != principal.tenant_id:
            raise HTTPException(status_code=403, detail="tenant_mismatch")
        if not principal.allows_patient(str(row["patient_id"])):
            raise HTTPException(status_code=403, detail="patient_access_denied")
        payload = json.loads(row["payload_json"])
        disclosure = self._apply_disclosure_gates(principal, payload, include_restricted=False)
        record_id = str(uuid.uuid4())
        with self._store.transaction() as conn:
            self._store.insert_arbitration_record(
                conn,
                record_id=record_id,
                comparison_id=comparison_id,
                tenant_id=row["tenant_id"],
                patient_id=row["patient_id"],
                batch_id=row["batch_id"],
                authorized_by=principal.actor_id,
                payload=disclosure,
            )
            conn.execute(
                """
                UPDATE arbitration_comparisons
                SET status = ?, updated_at = ?
                WHERE comparison_id = ?;
                """,
                (ArbitrationDisclosureState.AUTHORIZED.value, _utc_now(), comparison_id),
            )
        return {
            "record_id": record_id,
            "comparison_id": comparison_id,
            "disclosure_state": ArbitrationDisclosureState.AUTHORIZED.value,
            "arbitration": disclosure,
        }

    def list_draft_comparisons(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str, batch_id: Optional[str] = None
    ) -> Dict[str, Any]:
        if not principal.has_capability(MedxCapability.READ):
            raise HTTPException(status_code=403, detail="MEDX read capability required")
        if not principal.allows_patient(patient_id):
            raise HTTPException(status_code=403, detail="patient_access_denied")
        rows = self._store.list_arbitration_comparisons(
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            batch_id=batch_id,
            status=ArbitrationDisclosureState.DRAFT.value,
        )
        visible = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            visible.append(
                {
                    "comparison_id": row["comparison_id"],
                    "batch_id": row["batch_id"],
                    "disclosure_state": row["status"],
                    "summary": {
                        "subject": payload.get("subject"),
                        "relationship": payload.get("relationship"),
                        "grouping_reason": payload.get("grouping_reason"),
                    },
                }
            )
        return {
            "tenant_id": principal.tenant_id,
            "patient_id": patient_id,
            "draft_comparisons": visible,
            "automated_only": True,
            "clinical_truth_selected": False,
        }

    def get_comparison_for_review(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        comparison_id: str,
        include_restricted: bool = False,
    ) -> Dict[str, Any]:
        if not principal.has_capability(MedxCapability.READ):
            raise HTTPException(status_code=403, detail="MEDX read capability required")
        row = self._store.get_arbitration_comparison(comparison_id)
        if row is None:
            raise HTTPException(status_code=404, detail="comparison_not_found")
        if row["tenant_id"] != principal.tenant_id:
            raise HTTPException(status_code=403, detail="tenant_mismatch")
        if not principal.allows_patient(str(row["patient_id"])):
            raise HTTPException(status_code=403, detail="patient_access_denied")
        payload = json.loads(row["payload_json"])
        disclosure = self._apply_disclosure_gates(
            principal, payload, include_restricted=include_restricted
        )
        passages = self._clinician_resolvable_passages(disclosure)
        return {
            "comparison_id": comparison_id,
            "batch_id": row["batch_id"],
            "disclosure_state": row["status"],
            "arbitration": disclosure,
            "clinician_resolution": passages,
            "disclaimer": "Arbitration does not select clinical truth; reviewer must read cited passages.",
        }

    def mark_reconsideration_for_source(
        self, *, tenant_id: str, source_revision_key: str, reason: str
    ) -> int:
        return self._store.flag_arbitration_reconsideration(
            tenant_id=tenant_id,
            source_revision_key=source_revision_key,
            reason=reason,
        )

    def _apply_disclosure_gates(
        self,
        principal: MedxWorkflowPrincipal,
        payload: Dict[str, Any],
        *,
        include_restricted: bool,
    ) -> Dict[str, Any]:
        out = dict(payload)
        evidence = []
        withheld_sources: List[str] = []
        for ev in payload.get("evidence_used") or []:
            sid = str(ev.get("source_id") or "")
            if not principal.allows_source(sid):
                withheld_sources.append(sid)
                if not include_restricted:
                    redacted = dict(ev)
                    redacted["locator"] = {"redacted": True, "reason": "source_grant_denied"}
                    redacted["observed_value"] = None
                    redacted["interpretation"] = None
                    evidence.append(redacted)
                    continue
            evidence.append(ev)
        out["evidence_used"] = evidence
        if withheld_sources:
            out["comparison_withheld_partial"] = True
            out["withheld_source_ids"] = withheld_sources
            out["withheld_reason"] = "scope_or_citation_check_failed_for_one_or_more_sources"
        else:
            out["comparison_withheld_partial"] = False
        assertions = []
        for block in payload.get("producer_assertions") or []:
            assertions.append(dict(block))
        out["producer_assertions"] = assertions
        out["clinical_truth_selected"] = False
        return out

    def _clinician_resolvable_passages(self, disclosure: Dict[str, Any]) -> Dict[str, Any]:
        """Surface both original passages when the viewer can access them — for manual dispute resolution."""
        passages: List[Dict[str, Any]] = []
        for ev in disclosure.get("evidence_used") or []:
            loc = ev.get("locator") or {}
            if loc.get("redacted"):
                continue
            passages.append(
                {
                    "producer_claim": ev.get("claim_id"),
                    "source_id": ev.get("source_id"),
                    "path": loc.get("path"),
                    "passage_field": loc.get("passage_field"),
                    "span_start": loc.get("span_start"),
                    "span_end": loc.get("span_end"),
                    "assertion_excerpt": ev.get("interpretation") or str(ev.get("observed_value")),
                }
            )
        return {
            "open_both_passages_to_resolve": len(passages) >= 2
            and disclosure.get("relationship") == "substantive_disagreement",
            "passages": passages,
        }


def validated_output_from_dict(raw: Dict[str, Any]) -> ValidatedSpecialistOutput:
    claims = [StructuredClaim.from_dict(c) for c in raw.get("structured_claims") or []]
    return ValidatedSpecialistOutput(
        output_id=str(raw.get("output_id") or ""),
        tenant_id=str(raw.get("tenant_id") or ""),
        patient_id=str(raw.get("patient_id") or ""),
        evidence_snapshot_id=str(raw.get("evidence_snapshot_id") or ""),
        producer_id=str(raw.get("producer_id") or ""),
        producer_version=str(raw.get("producer_version") or ""),
        structured_claims=claims,
        validation_results=list(raw.get("validation_results") or []),
        validation_passed=bool(raw.get("validation_passed")),
    )


@lru_cache(maxsize=1)
def get_evidence_arbitration_service() -> EvidenceArbitrationService:
    return EvidenceArbitrationService()


def clear_evidence_arbitration_service_cache() -> None:
    get_evidence_arbitration_service.cache_clear()