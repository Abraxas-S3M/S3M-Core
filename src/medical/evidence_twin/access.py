"""PET access control — tenant, patient, and per-source visibility for reviewers."""

from __future__ import annotations

from typing import Dict, List, Optional, Set

from src.medical.evidence_twin.models import SourceResourceIdentity


def validate_scope(
    *,
    actor_tenant_id: str,
    actor_internal_patient_id: str,
    resource_tenant_id: str,
    resource_internal_patient_id: str,
) -> bool:
    if actor_tenant_id != resource_tenant_id:
        return False
    return actor_internal_patient_id == resource_internal_patient_id


def filter_visible_resources(
    resources: List[SourceResourceIdentity],
    *,
    tenant_id: str,
    internal_patient_id: str,
    granted_feed_ids: Set[str],
) -> List[SourceResourceIdentity]:
    visible: List[SourceResourceIdentity] = []
    for r in resources:
        if r.tenant_id != tenant_id:
            continue
        internal = str(r.payload.get("_internal_patient_id") or "")
        if internal != internal_patient_id:
            continue
        if r.feed_id in granted_feed_ids:
            visible.append(r)
    return visible


def standalone_source_view(resource: SourceResourceIdentity) -> Dict[str, object]:
    """When viewer lacks the peer feed, hide cross-source group metadata."""
    return {
        "source_resource": resource.to_dict(),
        "reconciliation": {
            "mode": "standalone_source",
            "cross_source_metadata_withheld": True,
        },
    }


def paired_view(
    left: SourceResourceIdentity,
    right: SourceResourceIdentity,
    relationship: Dict[str, object],
) -> Dict[str, object]:
    return {
        "left_source": left.to_dict(),
        "right_source": right.to_dict(),
        "relationship": relationship,
        "reconciliation": {"mode": "cross_source_authorized"},
    }


def can_access_resource(
    resource: SourceResourceIdentity,
    *,
    tenant_id: str,
    internal_patient_id: str,
    granted_feed_ids: Set[str],
) -> bool:
    internal = str(resource.payload.get("_internal_patient_id") or "")
    return (
        resource.tenant_id == tenant_id
        and internal == internal_patient_id
        and resource.feed_id in granted_feed_ids
    )


def reviewer_may_act_on_pair(
    left: Optional[SourceResourceIdentity],
    right: Optional[SourceResourceIdentity],
    *,
    tenant_id: str,
    internal_patient_id: str,
    granted_feed_ids: Set[str],
) -> bool:
    if left is None or right is None:
        return False
    return can_access_resource(
        left,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        granted_feed_ids=granted_feed_ids,
    ) and can_access_resource(
        right,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        granted_feed_ids=granted_feed_ids,
    )