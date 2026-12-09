"""Server-issued evidence snapshots — minimum authorized anchors at a committed checkpoint."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from src.medical.persistence.store import MedxPersistenceStore, _utc_now
from src.medical.workflow.citation import resolve_field_anchor
from src.medical.workflow.principal import MedxWorkflowPrincipal

SNAPSHOT_VERSION = "s3m.medx.evidence_snapshot.v1"
PRODUCER_POLICY_VERSION = "medx-producer-snapshot-2026.12"

# Bounded task → minimum evidence selector (synthetic FHIR checkpoint path only).
_TASK_ALLOWED_CLAIM_TYPES: dict[str, frozenset[str]] = {
    "summarize_hba1c_for_review_queue": frozenset({"lab_observation_summary"}),
}


@dataclass(frozen=True)
class IssuedEvidenceSnapshot:
    snapshot_id: str
    tenant_id: str
    patient_id: str
    bounded_task: str
    purpose: str
    committed_revision_key: str
    snapshot_version: str
    policy_version: str
    issued_at: str
    anchors: List[Dict[str, Any]]

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "snapshot_version": self.snapshot_version,
            "policy_version": self.policy_version,
            "issued_at": self.issued_at,
            "tenant_id": self.tenant_id,
            "patient_id": self.patient_id,
            "bounded_task": self.bounded_task,
            "purpose": self.purpose,
            "committed_revision_key": self.committed_revision_key,
            "anchors": list(self.anchors),
        }


def allowed_claim_types_for_task(bounded_task: str) -> frozenset[str]:
    return _TASK_ALLOWED_CLAIM_TYPES.get(bounded_task, frozenset())


def _stable_anchor_id(
    *,
    snapshot_id: str,
    source_namespace: str,
    opaque_revision: str,
    resource_type: str,
    resource_id: str,
    json_pointer: str,
) -> str:
    material = "|".join(
        [snapshot_id, source_namespace, opaque_revision, resource_type, resource_id, json_pointer]
    )
    return str(uuid.uuid5(uuid.NAMESPACE_URL, material))


def _select_hba1c_anchors(
    *,
    snapshot_id: str,
    bundle: dict[str, Any],
    delivery: dict[str, Any],
) -> List[Dict[str, Any]]:
    """Minimum lab anchor for HbA1c review — one Observation field locator."""
    anchors: List[Dict[str, Any]] = []
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if str(res.get("resourceType") or "") != "Observation":
            continue
        if "hba1c" not in str(res.get("id") or "").lower():
            continue
        resource_id = str(res.get("id") or "")
        pointer = "/valueQuantity/value"
        resolve_field_anchor(
            bundle,
            resource_type="Observation",
            resource_id=resource_id,
            json_pointer=pointer,
        )
        anchors.append(
            {
                "anchor_id": _stable_anchor_id(
                    snapshot_id=snapshot_id,
                    source_namespace=str(delivery["source_id"]),
                    opaque_revision=str(delivery["opaque_revision"]),
                    resource_type="Observation",
                    resource_id=resource_id,
                    json_pointer=pointer,
                ),
                "source_namespace": str(delivery["source_id"]),
                "opaque_revision": str(delivery["opaque_revision"]),
                "content_digest": str(delivery["content_sha256"]),
                "resource_type": "Observation",
                "resource_id": resource_id,
                "resource_path": f"Observation/{resource_id}",
                "field_locator": {"kind": "field", "json_pointer": pointer},
                "verified_span": None,
            }
        )
        break
    return anchors


def issue_evidence_snapshot(
    store: MedxPersistenceStore,
    *,
    principal: MedxWorkflowPrincipal,
    patient_id: str,
    bounded_task: str,
    purpose: str,
    committed_revision_key: str,
) -> IssuedEvidenceSnapshot:
    """Issue a server-bound snapshot; producer copies of evidence are not trusted."""
    if not principal.allows_patient(patient_id):
        raise PermissionError(f"patient {patient_id!r} outside workflow grants")
    delivery = store.get_accepted_delivery_by_revision_key(
        tenant_id=principal.tenant_id, source_revision_key=committed_revision_key
    )
    if delivery is None:
        raise ValueError("committed_revision_key does not resolve to accepted evidence")
    if str(delivery.get("patient_id") or "") != patient_id:
        raise ValueError("patient_id does not match committed delivery")
    if not principal.allows_source(str(delivery["source_id"])):
        raise PermissionError(f"source {delivery['source_id']!r} not authorized for principal")

    snapshot_id = str(uuid.uuid4())
    bundle = delivery["bundle"]
    if bounded_task == "summarize_hba1c_for_review_queue":
        anchors = _select_hba1c_anchors(snapshot_id=snapshot_id, bundle=bundle, delivery=delivery)
    else:
        anchors = []

    if not anchors:
        raise ValueError("no authorized evidence selected for bounded task")

    issued_at = _utc_now()
    with store.transaction() as conn:
        store.insert_producer_evidence_snapshot(
            conn,
            snapshot_id=snapshot_id,
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            bounded_task=bounded_task,
            purpose=purpose,
            committed_revision_key=committed_revision_key,
            snapshot_version=SNAPSHOT_VERSION,
            policy_version=PRODUCER_POLICY_VERSION,
            issued_at=issued_at,
            anchors=anchors,
        )
    return IssuedEvidenceSnapshot(
        snapshot_id=snapshot_id,
        tenant_id=principal.tenant_id,
        patient_id=patient_id,
        bounded_task=bounded_task,
        purpose=purpose,
        committed_revision_key=committed_revision_key,
        snapshot_version=SNAPSHOT_VERSION,
        policy_version=PRODUCER_POLICY_VERSION,
        issued_at=issued_at,
        anchors=anchors,
    )