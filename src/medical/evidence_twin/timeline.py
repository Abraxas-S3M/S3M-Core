"""PET timeline extensions — lineage, disagreements, reconciliation status."""

from __future__ import annotations

from typing import Dict, List, Optional, Set

from src.medical.evidence_twin.access import can_access_resource, standalone_source_view
from src.medical.evidence_twin.models import SourceResourceIdentity
from src.medical.evidence_twin.quantities import display_quantity
from src.medical.evidence_twin.store import PatientEvidenceStore


def build_evidence_timeline(
    store: PatientEvidenceStore,
    *,
    tenant_id: str,
    internal_patient_id: str,
    granted_feed_ids: Set[str],
) -> List[Dict[str, object]]:
    """Merge authorized source events with reconciliation metadata."""
    keys = store.candidate_keys(tenant_id=tenant_id, internal_patient_id=internal_patient_id)
    events: List[Dict[str, object]] = []

    rel_by_key: Dict[str, List[str]] = {}
    for rel in store.relationships.values():
        if rel.tenant_id != tenant_id or rel.internal_patient_id != internal_patient_id:
            continue
        for sk in (rel.left_scoped_key, rel.right_scoped_key):
            rel_by_key.setdefault(sk, []).append(rel.relationship_id)

    for key in keys:
        res = store.get_resource(key)
        if res is None:
            continue
        if not can_access_resource(
            res,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        ):
            continue
        peer_visible = _peer_visible_for_resource(
            store, res, tenant_id, internal_patient_id, granted_feed_ids
        )
        qty = display_quantity(res.payload)
        label = str(res.payload.get("display") or res.resource_type)
        if qty and qty.get("value") is not None:
            label = f"{label}: {qty['value']}{qty.get('unit') or ''}"

        related_ids = rel_by_key.get(key, [])
        reconciliation_status = "unlinked"
        disagreements: List[Dict[str, object]] = []
        lineage: List[Dict[str, str]] = [
            {
                "feed_id": res.feed_id,
                "source_version": res.source_version,
                "identifier_namespace": res.identifier_namespace,
            }
        ]

        if related_ids and peer_visible:
            rel = store.relationships[related_ids[0]]
            reconciliation_status = rel.status
            if rel.quantity_resolution == "unresolved_contradiction_preserved":
                disagreements.append(
                    {
                        "type": "contradictory_measurements",
                        "detail": rel.quantity_detail,
                        "relationship_id": rel.relationship_id,
                    }
                )
            elif rel.quantity_resolution == "unresolved_incompatible_units":
                disagreements.append(
                    {
                        "type": "incompatible_units",
                        "detail": rel.quantity_detail,
                        "relationship_id": rel.relationship_id,
                    }
                )
        elif related_ids and not peer_visible:
            reconciliation_status = "standalone_source"

        events.append(
            {
                "occurred_at": res.occurred_at,
                "type": "laboratory",
                "label": label,
                "reference": res.scoped_key,
                "source_lineage": lineage,
                "reconciliation_status": reconciliation_status,
                "disagreements": disagreements,
                "explanation": _explanation_for_resource(store, key, peer_visible),
                "quantity": qty,
            }
        )

    events.sort(key=lambda e: str(e.get("occurred_at") or ""), reverse=True)
    return events


def evidence_detail_for_viewer(
    store: PatientEvidenceStore,
    scoped_key: str,
    *,
    tenant_id: str,
    internal_patient_id: str,
    granted_feed_ids: Set[str],
) -> Dict[str, object]:
    res = store.get_resource(scoped_key)
    if res is None:
        return {"error": "not_found"}
    if not can_access_resource(
        res,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        granted_feed_ids=granted_feed_ids,
    ):
        return {"error": "access_denied"}
    peer = _find_peer(store, res)
    if peer is None or not can_access_resource(
        peer,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        granted_feed_ids=granted_feed_ids,
    ):
        return standalone_source_view(res)
    rel_id = _relationship_between(store, res.scoped_key, peer.scoped_key)
    rel_dict = store.relationships[rel_id].to_dict() if rel_id else {}
    return {
        "left_source": res.to_dict(),
        "right_source": peer.to_dict(),
        "relationship": rel_dict,
        "reconciliation": {"mode": "cross_source_authorized"},
        "decision_history": [
            d.to_dict()
            for d in store.decisions.values()
            if d.relationship_id == rel_id
        ],
    }


def _peer_visible_for_resource(
    store: PatientEvidenceStore,
    res: SourceResourceIdentity,
    tenant_id: str,
    internal_patient_id: str,
    granted_feed_ids: Set[str],
) -> bool:
    peer = _find_peer(store, res)
    if peer is None:
        return False
    return can_access_resource(
        peer,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        granted_feed_ids=granted_feed_ids,
    )


def _find_peer(
    store: PatientEvidenceStore, res: SourceResourceIdentity
) -> Optional[SourceResourceIdentity]:
    for rel in store.relationships.values():
        if res.scoped_key == rel.left_scoped_key:
            return store.get_resource(rel.right_scoped_key)
        if res.scoped_key == rel.right_scoped_key:
            return store.get_resource(rel.left_scoped_key)
    return None


def _relationship_between(store: PatientEvidenceStore, a: str, b: str) -> Optional[str]:
    for rel in store.relationships.values():
        pair = {rel.left_scoped_key, rel.right_scoped_key}
        if a in pair and b in pair:
            return rel.relationship_id
    return None


def _explanation_for_resource(
    store: PatientEvidenceStore, scoped_key: str, peer_visible: bool
) -> str:
    for rel in store.relationships.values():
        if scoped_key in {rel.left_scoped_key, rel.right_scoped_key}:
            if not peer_visible:
                return "Standalone source view; peer feed not authorized for this viewer."
            return rel.explanation
    return "No cross-source relationship proposed."