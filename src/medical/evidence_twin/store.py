"""In-memory PET store with tenant/patient indexes (synthetic runtime; no PHI persistence)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from src.medical.evidence_twin.models import (
    ChangeBriefImpact,
    ProposedRelationship,
    ReviewDecision,
    SourceResourceIdentity,
    VerifiedPatientMapping,
)


@dataclass
class PatientEvidenceStore:
    resources: Dict[str, SourceResourceIdentity] = field(default_factory=dict)
    mappings: List[VerifiedPatientMapping] = field(default_factory=list)
    relationships: Dict[str, ProposedRelationship] = field(default_factory=dict)
    decisions: Dict[str, ReviewDecision] = field(default_factory=dict)
    impacts: List[ChangeBriefImpact] = field(default_factory=list)
    relationship_pair_index: Set[Tuple[str, str]] = field(default_factory=set)
    resources_by_patient: Dict[str, List[str]] = field(default_factory=dict)

    def reset(self) -> None:
        self.resources.clear()
        self.mappings.clear()
        self.relationships.clear()
        self.decisions.clear()
        self.impacts.clear()
        self.relationship_pair_index.clear()
        self.resources_by_patient.clear()

    def load_mappings(self, mappings: List[VerifiedPatientMapping]) -> None:
        self.mappings = list(mappings)

    def resolve_internal_patient(
        self, tenant_id: str, feed_id: str, patient_source_id: str
    ) -> Optional[str]:
        try:
            from src.medical.pet.identity_binding.reconciliation_adapter import (
                resolve_internal_patient_from_bindings,
            )
            from src.medical.pet.identity_binding.service import get_patient_identity_binding_service

            bound = resolve_internal_patient_from_bindings(
                get_patient_identity_binding_service().binding_store,
                tenant_id=tenant_id,
                feed_id=feed_id,
                patient_source_id=patient_source_id,
            )
            if bound:
                return bound
        except Exception:
            pass
        for m in self.mappings:
            if (
                m.tenant_id == tenant_id
                and m.feed_id == feed_id
                and m.patient_source_id == patient_source_id
                and m.verified
            ):
                return m.internal_patient_id
        return None

    def upsert_resource(self, resource: SourceResourceIdentity, internal_patient_id: str) -> None:
        self.resources[resource.scoped_key] = resource
        bucket = self.resources_by_patient.setdefault(
            f"{resource.tenant_id}|{internal_patient_id}", []
        )
        if resource.scoped_key not in bucket:
            bucket.append(resource.scoped_key)

    def get_resource(self, scoped_key: str) -> Optional[SourceResourceIdentity]:
        return self.resources.get(scoped_key)

    def candidate_keys(
        self, *, tenant_id: str, internal_patient_id: str, feed_id: Optional[str] = None
    ) -> List[str]:
        keys = self.resources_by_patient.get(f"{tenant_id}|{internal_patient_id}", [])
        if feed_id is None:
            return list(keys)
        return [k for k in keys if self.resources[k].feed_id == feed_id]

    def relationship_pair_key(self, a: str, b: str) -> Tuple[str, str]:
        return tuple(sorted((a, b)))

    def has_relationship_pair(self, a: str, b: str) -> bool:
        return self.relationship_pair_index.__contains__(self.relationship_pair_key(a, b))

    def add_relationship(self, rel: ProposedRelationship) -> None:
        self.relationships[rel.relationship_id] = rel
        self.relationship_pair_index.add(
            self.relationship_pair_key(rel.left_scoped_key, rel.right_scoped_key)
        )

    def add_decision(self, decision: ReviewDecision) -> None:
        self.decisions[decision.decision_id] = decision

    def decisions_for_relationship(self, relationship_id: str) -> List[ReviewDecision]:
        return [d for d in self.decisions.values() if d.relationship_id == relationship_id]

    def add_impact(self, impact: ChangeBriefImpact) -> None:
        self.impacts.append(impact)