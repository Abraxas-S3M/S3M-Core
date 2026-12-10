"""Server-derived MEDX workflow principal — grants are never taken from request bodies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import FrozenSet

from src.medical.workflow.capabilities import MedxCapability, normalize_capabilities


@dataclass(frozen=True)
class MedxWorkflowPrincipal:
    actor_id: str
    tenant_id: str
    capabilities: FrozenSet[MedxCapability]
    patient_grants: FrozenSet[str]
    source_grants: FrozenSet[str]
    auth_source: str
    # Optional binding to versioned lifecycle grants evaluated at the service boundary.
    access_grant_ids: FrozenSet[str] = field(default_factory=frozenset)

    def has_capability(self, capability: MedxCapability) -> bool:
        return capability in self.capabilities

    def allows_patient(self, patient_id: str) -> bool:
        pid = (patient_id or "").strip()
        if not pid:
            return False
        if "*" in self.patient_grants:
            return True
        if pid in self.patient_grants:
            return True
        for grant in self.patient_grants:
            if grant.endswith("*") and pid.startswith(grant[:-1]):
                return True
        return False

    def allows_source(self, source_id: str) -> bool:
        sid = (source_id or "").strip()
        if not sid:
            return False
        if "*" in self.source_grants:
            return True
        return sid in self.source_grants

    def to_public_dict(self) -> dict:
        return {
            "actor_id": self.actor_id,
            "tenant_id": self.tenant_id,
            "capabilities": sorted(c.value for c in self.capabilities),
            "auth_source": self.auth_source,
        }


def principal_from_mapping(actor_id: str, mapping: dict, *, auth_source: str) -> MedxWorkflowPrincipal | None:
    if not isinstance(mapping, dict):
        return None
    tenant = str(mapping.get("tenant_id") or "").strip()
    if not tenant:
        return None
    caps = normalize_capabilities(mapping.get("capabilities") or [])
    if not caps:
        return None
    patients = mapping.get("patient_grants") or []
    sources = mapping.get("source_grants") or []
    if not isinstance(patients, (list, tuple)) or not isinstance(sources, (list, tuple)):
        return None
    grant_ids = mapping.get("access_grant_ids") or []
    bound_grants = frozenset()
    if isinstance(grant_ids, (list, tuple)):
        bound_grants = frozenset(str(g).strip() for g in grant_ids if str(g).strip())
    return MedxWorkflowPrincipal(
        actor_id=actor_id,
        tenant_id=tenant,
        capabilities=frozenset(caps),
        patient_grants=frozenset(str(p).strip() for p in patients if str(p).strip()),
        source_grants=frozenset(str(s).strip() for s in sources if str(s).strip()),
        auth_source=auth_source,
        access_grant_ids=bound_grants,
    )