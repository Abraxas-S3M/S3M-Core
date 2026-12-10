"""Bridge durable MPI bindings into evidence-twin feed resolution (synthetic feeds)."""

from __future__ import annotations

from typing import Optional

from src.medical.evidence_twin.fixtures import FEED_LAB_A, FEED_LAB_B
from src.medical.pet.identity_binding.fixtures import (
    SITE_A_AUTHORITY,
    SITE_A_NAMESPACE,
    SITE_B_AUTHORITY,
    SITE_B_NAMESPACE,
    SYNTHETIC_TENANT,
)
from src.medical.pet.identity_binding.models import SourcePatientIdentityKey
from src.medical.pet.identity_binding.store import PatientIdentityBindingStore

_FEED_AUTHORITY = {
    FEED_LAB_A: (SITE_A_AUTHORITY, SITE_A_NAMESPACE),
    FEED_LAB_B: (SITE_B_AUTHORITY, SITE_B_NAMESPACE),
}


def resolve_internal_patient_from_bindings(
    store: PatientIdentityBindingStore,
    *,
    tenant_id: str,
    feed_id: str,
    patient_source_id: str,
) -> Optional[str]:
    """Prefer confirmed MPI mapping over curated in-memory fixtures when present."""
    mapping = _FEED_AUTHORITY.get(feed_id)
    if mapping is None:
        return None
    authority, namespace = mapping
    key = SourcePatientIdentityKey(
        tenant_id=tenant_id or SYNTHETIC_TENANT,
        assigning_authority=authority,
        source_namespace=namespace,
        source_identifier=patient_source_id,
    )
    return store.resolve_confirmed_internal_patient(key)