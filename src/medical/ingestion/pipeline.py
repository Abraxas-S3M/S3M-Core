"""FHIR delivery ingestion — idempotent, ordered revisions, atomic bundle rejection."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.fhir.validate import validate_bundle_minimum, validate_intake_bundle_shape
from src.medical.persistence.store import MedxPersistenceStore, revision_key, _utc_now


def _bundle_sha256(bundle: Dict[str, Any]) -> str:
    canonical = json.dumps(bundle, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _patient_id_from_bundle(bundle: Dict[str, Any]) -> Optional[str]:
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "Patient" and res.get("id"):
            return str(res["id"])
    return None


def _condition_logical_keys(bundle: Dict[str, Any]) -> List[str]:
    keys: List[str] = []
    patient_id = _patient_id_from_bundle(bundle) or "unknown"
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") != "Condition":
            continue
        code = res.get("code") or {}
        coding = (code.get("coding") or [{}])[0]
        code_val = coding.get("code") or res.get("id") or "condition"
        keys.append(f"{patient_id}:condition:{code_val}")
    return keys


@dataclass
class IngestResult:
    status: str
    delivery_id: str
    tenant_id: str
    source_id: str
    opaque_revision: str
    content_sha256: str
    source_revision_key: Optional[str] = None
    learned_at: Optional[str] = None
    pending_reason: Optional[str] = None
    findings_created: int = 0
    logical_tasks: int = 0
    messages: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "delivery_id": self.delivery_id,
            "tenant_id": self.tenant_id,
            "source_id": self.source_id,
            "opaque_revision": self.opaque_revision,
            "content_sha256": self.content_sha256,
            "source_revision_key": self.source_revision_key,
            "learned_at": self.learned_at,
            "pending_reason": self.pending_reason,
            "findings_created": self.findings_created,
            "logical_tasks": self.logical_tasks,
            "messages": list(self.messages),
        }


def ingest_fhir_delivery(
    store: MedxPersistenceStore,
    *,
    tenant_id: str,
    source_id: str,
    delivery_id: str,
    opaque_revision: str,
    bundle: Dict[str, Any],
    revision_seq: Optional[int] = None,
    learned_at: Optional[str] = None,
    reference_map_resolved: bool = True,
    source_accessible: bool = True,
    bundle_validation: str = "full",
) -> IngestResult:
    """Apply one FHIR bundle delivery with fail-closed validation and idempotent retries."""
    content_sha256 = _bundle_sha256(bundle)
    received_at = _utc_now()
    learned = learned_at or received_at

    existing = store.get_delivery(tenant_id=tenant_id, delivery_id=delivery_id)
    if existing is not None:
        return IngestResult(
            status="duplicate",
            delivery_id=delivery_id,
            tenant_id=tenant_id,
            source_id=source_id,
            opaque_revision=opaque_revision,
            content_sha256=content_sha256,
            source_revision_key=revision_key(
                tenant_id=tenant_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                content_sha256=content_sha256,
            )
            if existing.status == "accepted"
            else None,
            learned_at=existing.learned_at,
            messages=["delivery_already_recorded"],
        )

    if not reference_map_resolved:
        with store.transaction() as conn:
            store.insert_delivery(
                conn,
                tenant_id=tenant_id,
                delivery_id=delivery_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                revision_seq=revision_seq,
                content_sha256=content_sha256,
                bundle_json=json.dumps(bundle, sort_keys=True),
                status="pending_reference_map",
                received_at=received_at,
                learned_at=None,
                rejection_reason=None,
                patient_id=_patient_id_from_bundle(bundle),
            )
        return IngestResult(
            status="pending_reference_map",
            delivery_id=delivery_id,
            tenant_id=tenant_id,
            source_id=source_id,
            opaque_revision=opaque_revision,
            content_sha256=content_sha256,
            pending_reason="reference_mapping_unresolved",
            messages=["awaiting_reference_map"],
        )

    if bundle_validation == "intake":
        validation_errors = validate_intake_bundle_shape(bundle)
    else:
        validation_errors = validate_bundle_minimum(bundle)
    if validation_errors:
        reason = ";".join(validation_errors)
        with store.transaction() as conn:
            store.insert_delivery(
                conn,
                tenant_id=tenant_id,
                delivery_id=delivery_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                revision_seq=revision_seq,
                content_sha256=content_sha256,
                bundle_json=json.dumps(bundle, sort_keys=True),
                status="rejected",
                received_at=received_at,
                learned_at=None,
                rejection_reason=reason,
                patient_id=_patient_id_from_bundle(bundle),
            )
        return IngestResult(
            status="rejected",
            delivery_id=delivery_id,
            tenant_id=tenant_id,
            source_id=source_id,
            opaque_revision=opaque_revision,
            content_sha256=content_sha256,
            pending_reason=reason,
            messages=["bundle_rejected_atomically"],
        )

    if store.competing_revision_content(
        tenant_id=tenant_id,
        source_id=source_id,
        opaque_revision=opaque_revision,
        content_sha256=content_sha256,
    ):
        with store.transaction() as conn:
            store.insert_delivery(
                conn,
                tenant_id=tenant_id,
                delivery_id=delivery_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                revision_seq=revision_seq,
                content_sha256=content_sha256,
                bundle_json=json.dumps(bundle, sort_keys=True),
                status="rejected",
                received_at=received_at,
                learned_at=None,
                rejection_reason="competing_content_under_same_opaque_revision",
                patient_id=_patient_id_from_bundle(bundle),
            )
        return IngestResult(
            status="rejected",
            delivery_id=delivery_id,
            tenant_id=tenant_id,
            source_id=source_id,
            opaque_revision=opaque_revision,
            content_sha256=content_sha256,
            pending_reason="competing_opaque_revision",
            messages=["competing_content_rejected"],
        )

    if revision_seq is not None:
        max_seq = store.max_accepted_revision_seq(tenant_id=tenant_id, source_id=source_id)
        if max_seq is not None and revision_seq < max_seq:
            with store.transaction() as conn:
                store.insert_delivery(
                    conn,
                    tenant_id=tenant_id,
                    delivery_id=delivery_id,
                    source_id=source_id,
                    opaque_revision=opaque_revision,
                    revision_seq=revision_seq,
                    content_sha256=content_sha256,
                    bundle_json=json.dumps(bundle, sort_keys=True),
                    status="pending_revision_order",
                    received_at=received_at,
                    learned_at=None,
                    rejection_reason=None,
                    patient_id=_patient_id_from_bundle(bundle),
                )
            return IngestResult(
                status="pending_revision_order",
                delivery_id=delivery_id,
                tenant_id=tenant_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                content_sha256=content_sha256,
                pending_reason="revision_sequence_out_of_order",
                messages=["awaiting_revision_order"],
            )

    if not source_accessible:
        with store.transaction() as conn:
            store.insert_delivery(
                conn,
                tenant_id=tenant_id,
                delivery_id=delivery_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                revision_seq=revision_seq,
                content_sha256=content_sha256,
                bundle_json=json.dumps(bundle, sort_keys=True),
                status="accepted",
                received_at=received_at,
                learned_at=learned,
                rejection_reason="source_access_lost",
                patient_id=_patient_id_from_bundle(bundle),
            )
        return IngestResult(
            status="accepted_source_lost",
            delivery_id=delivery_id,
            tenant_id=tenant_id,
            source_id=source_id,
            opaque_revision=opaque_revision,
            content_sha256=content_sha256,
            learned_at=learned,
            pending_reason="source_access_lost",
            messages=["accepted_without_live_source"],
        )

    rev_key = revision_key(
        tenant_id=tenant_id,
        source_id=source_id,
        opaque_revision=opaque_revision,
        content_sha256=content_sha256,
    )
    patient_id = _patient_id_from_bundle(bundle) or "unknown"
    findings_created = 0
    logical_keys = _condition_logical_keys(bundle)

    try:
        with store.transaction() as conn:
            store.insert_delivery(
                conn,
                tenant_id=tenant_id,
                delivery_id=delivery_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                revision_seq=revision_seq,
                content_sha256=content_sha256,
                bundle_json=json.dumps(bundle, sort_keys=True),
                status="accepted",
                received_at=received_at,
                learned_at=learned,
                rejection_reason=None,
                patient_id=patient_id,
            )
            store.upsert_source_head(
                conn,
                tenant_id=tenant_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                content_sha256=content_sha256,
                learned_at=learned,
            )
            for lk in logical_keys:
                store.record_amendment_impact(
                    conn,
                    tenant_id=tenant_id,
                    logical_key=lk,
                    source_revision_key=rev_key,
                    learned_at=learned,
                )
                store.get_or_create_task(conn, tenant_id=tenant_id, logical_key=lk, now=learned)
                external_id = f"finding-{lk}"
                store.upsert_finding(
                    conn,
                    tenant_id=tenant_id,
                    patient_id=patient_id,
                    source_revision_key=rev_key,
                    external_id=external_id,
                    display_summary=f"Synthetic condition follow-up for {lk}",
                    restricted=False,
                    producer_id=None,
                    payload={
                        "logical_key": lk,
                        "source_revision_key": rev_key,
                    },
                )
                findings_created += 1
    except Exception as exc:
        with store.transaction() as conn:
            store.insert_delivery(
                conn,
                tenant_id=tenant_id,
                delivery_id=delivery_id,
                source_id=source_id,
                opaque_revision=opaque_revision,
                revision_seq=revision_seq,
                content_sha256=content_sha256,
                bundle_json=json.dumps(bundle, sort_keys=True),
                status="rejected",
                received_at=received_at,
                learned_at=None,
                rejection_reason=f"interrupted_apply:{exc.__class__.__name__}",
                patient_id=patient_id,
            )
        return IngestResult(
            status="rejected",
            delivery_id=delivery_id,
            tenant_id=tenant_id,
            source_id=source_id,
            opaque_revision=opaque_revision,
            content_sha256=content_sha256,
            pending_reason="interrupted_evidence_to_task_update",
            messages=["retry_after_interrupted_update"],
        )

    return IngestResult(
        status="accepted",
        delivery_id=delivery_id,
        tenant_id=tenant_id,
        source_id=source_id,
        opaque_revision=opaque_revision,
        content_sha256=content_sha256,
        source_revision_key=rev_key,
        learned_at=learned,
        findings_created=findings_created,
        logical_tasks=store.logical_open_task_count(tenant_id=tenant_id),
        messages=["ingestion_complete"],
    )


def replay_historical_snapshot(store: MedxPersistenceStore, *, tenant_id: str) -> List[Dict[str, Any]]:
    """Return accepted deliveries ordered by when MEDX learned the facts."""
    rows = store.connection().execute(
        """
        SELECT delivery_id, source_id, opaque_revision, content_sha256, learned_at, received_at, status
        FROM deliveries
        WHERE tenant_id = ? AND learned_at IS NOT NULL
        ORDER BY learned_at ASC, received_at ASC;
        """,
        (tenant_id,),
    ).fetchall()
    return [dict(r) for r in rows]