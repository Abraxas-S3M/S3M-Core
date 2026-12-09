"""PET data model — four distinct reconciliation concepts with audit fields."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

RelationshipStatus = Literal[
    "proposed",
    "confirmed",
    "rejected",
    "reversed",
    "amendment_pending_review",
]
QuantityResolution = Literal[
    "comparable",
    "converted",
    "unresolved_incompatible_units",
    "unresolved_ambiguous_method",
    "unresolved_missing_value",
    "unresolved_contradiction_preserved",
]


@dataclass(frozen=True)
class SourceResourceIdentity:
    """Immutable identity of one clinical event as issued by an upstream feed."""

    tenant_id: str
    feed_id: str
    source_resource_id: str
    identifier_namespace: str
    source_version: str
    patient_source_id: str
    resource_type: str
    occurred_at: str
    payload: Dict[str, Any]

    @property
    def scoped_key(self) -> str:
        return f"{self.tenant_id}|{self.feed_id}|{self.identifier_namespace}|{self.source_resource_id}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "feed_id": self.feed_id,
            "source_resource_id": self.source_resource_id,
            "identifier_namespace": self.identifier_namespace,
            "source_version": self.source_version,
            "patient_source_id": self.patient_source_id,
            "resource_type": self.resource_type,
            "occurred_at": self.occurred_at,
            "payload": dict(self.payload),
            "scoped_key": self.scoped_key,
        }


@dataclass(frozen=True)
class VerifiedPatientMapping:
    """Verified link from a feed-local patient id to the internal PET patient id."""

    tenant_id: str
    feed_id: str
    patient_source_id: str
    identifier_namespace: str
    internal_patient_id: str
    mapping_version: str
    verified: bool
    reason_code: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "feed_id": self.feed_id,
            "patient_source_id": self.patient_source_id,
            "identifier_namespace": self.identifier_namespace,
            "internal_patient_id": self.internal_patient_id,
            "mapping_version": self.mapping_version,
            "verified": self.verified,
            "reason_code": self.reason_code,
        }


@dataclass
class ProposedRelationship:
    """Candidate same-event link between two source resources (not a decision)."""

    relationship_id: str
    tenant_id: str
    internal_patient_id: str
    left_scoped_key: str
    right_scoped_key: str
    status: RelationshipStatus
    matching_rule_version: str
    reason_codes: List[str] = field(default_factory=list)
    explanation: str = ""
    quantity_resolution: Optional[QuantityResolution] = None
    quantity_detail: Dict[str, Any] = field(default_factory=dict)
    prior_decision_id: Optional[str] = None
    influenced_finding_ids: List[str] = field(default_factory=list)
    source_versions: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "relationship_id": self.relationship_id,
            "tenant_id": self.tenant_id,
            "internal_patient_id": self.internal_patient_id,
            "left_scoped_key": self.left_scoped_key,
            "right_scoped_key": self.right_scoped_key,
            "status": self.status,
            "matching_rule_version": self.matching_rule_version,
            "reason_codes": list(self.reason_codes),
            "explanation": self.explanation,
            "quantity_resolution": self.quantity_resolution,
            "quantity_detail": dict(self.quantity_detail),
            "prior_decision_id": self.prior_decision_id,
            "influenced_finding_ids": list(self.influenced_finding_ids),
            "source_versions": dict(self.source_versions),
        }


@dataclass(frozen=True)
class ReviewDecision:
    """Authorized human decision about a proposed relationship."""

    decision_id: str
    relationship_id: str
    tenant_id: str
    internal_patient_id: str
    action: Literal["confirm", "reject", "reverse"]
    reviewer_id: str
    reason_code: str
    left_source_version: str
    right_source_version: str
    prior_decision_id: Optional[str]
    created_at: str
    immutable: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "relationship_id": self.relationship_id,
            "tenant_id": self.tenant_id,
            "internal_patient_id": self.internal_patient_id,
            "action": self.action,
            "reviewer_id": self.reviewer_id,
            "reason_code": self.reason_code,
            "left_source_version": self.left_source_version,
            "right_source_version": self.right_source_version,
            "prior_decision_id": self.prior_decision_id,
            "created_at": self.created_at,
            "immutable": self.immutable,
        }


@dataclass
class ChangeBriefImpact:
    """Downstream correction tied to a reconciled relationship (for clinician Change Brief)."""

    impact_id: str
    relationship_id: str
    finding_id: str
    change_type: Literal["correction", "reversal"]
    summary: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "impact_id": self.impact_id,
            "relationship_id": self.relationship_id,
            "finding_id": self.finding_id,
            "change_type": self.change_type,
            "summary": self.summary,
        }