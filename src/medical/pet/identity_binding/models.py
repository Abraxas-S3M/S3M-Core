"""Identity mapping versions and reviewer decisions — separate from resource source_bindings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

MappingStatus = Literal["pending", "confirmed", "retired", "superseded", "ambiguous"]
DecisionAction = Literal["confirm", "retire", "correct"]
ScopeState = Literal["restricted", "established"]
ReprocessState = Literal["pending", "in_progress", "complete", "failed"]
ReprocessObjectType = Literal[
    "finding",
    "task",
    "snapshot",
    "pending_research_input",
    "source_revision",
]


@dataclass(frozen=True)
class SourcePatientIdentityKey:
    """Upstreams issue patient ids within an assigning authority and source namespace."""

    tenant_id: str
    assigning_authority: str
    source_namespace: str
    source_identifier: str

    def composite(self) -> str:
        return "|".join(
            (self.tenant_id, self.assigning_authority, self.source_namespace, self.source_identifier)
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "assigning_authority": self.assigning_authority,
            "source_namespace": self.source_namespace,
            "source_identifier": self.source_identifier,
        }


@dataclass(frozen=True)
class IdentityEvidence:
    """Synthetic demographic anchors used for MPI review — not clinical conclusions."""

    given_name_hash: str
    family_name_hash: str
    birth_date: Optional[str] = None
    sex: Optional[str] = None
    intake_key: Optional[str] = None
    source_adapter_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "given_name_hash": self.given_name_hash,
            "family_name_hash": self.family_name_hash,
            "birth_date": self.birth_date,
            "sex": self.sex,
            "intake_key": self.intake_key,
            "source_adapter_id": self.source_adapter_id,
        }


@dataclass
class PatientIdentityMappingVersion:
    """Immutable mapping version from a source patient id to an internal PET patient key."""

    mapping_version_id: str
    identity_key_id: int
    tenant_id: str
    assigning_authority: str
    source_namespace: str
    source_identifier: str
    internal_patient_id: str
    evidence: Dict[str, Any]
    effective_time: str
    recorded_time: str
    version: int
    status: MappingStatus
    prior_mapping_version_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mapping_version_id": self.mapping_version_id,
            "identity_key_id": self.identity_key_id,
            "tenant_id": self.tenant_id,
            "assigning_authority": self.assigning_authority,
            "source_namespace": self.source_namespace,
            "source_identifier": self.source_identifier,
            "internal_patient_id": self.internal_patient_id,
            "evidence": dict(self.evidence),
            "effective_time": self.effective_time,
            "recorded_time": self.recorded_time,
            "version": self.version,
            "status": self.status,
            "prior_mapping_version_id": self.prior_mapping_version_id,
        }


@dataclass(frozen=True)
class PatientIdentityDecision:
    """Authorized human decision on a mapping version (append-only audit)."""

    decision_id: str
    mapping_version_id: str
    tenant_id: str
    action: DecisionAction
    reviewer_id: str
    reason_code: str
    expected_version: int
    recorded_at: str
    correction_internal_patient_id: Optional[str] = None
    new_mapping_version_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "mapping_version_id": self.mapping_version_id,
            "tenant_id": self.tenant_id,
            "action": self.action,
            "reviewer_id": self.reviewer_id,
            "reason_code": self.reason_code,
            "expected_version": self.expected_version,
            "recorded_at": self.recorded_at,
            "correction_internal_patient_id": self.correction_internal_patient_id,
            "new_mapping_version_id": self.new_mapping_version_id,
        }


@dataclass
class IdentityCorrectionReprocessItem:
    """Downstream artifact marked for controlled reprocessing after a binding correction."""

    reprocess_id: str
    decision_id: str
    object_type: ReprocessObjectType
    object_id: str
    patient_id: str
    state: ReprocessState
    recorded_at: str
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "reprocess_id": self.reprocess_id,
            "decision_id": self.decision_id,
            "object_type": self.object_type,
            "object_id": self.object_id,
            "patient_id": self.patient_id,
            "state": self.state,
            "recorded_at": self.recorded_at,
            "summary": self.summary,
        }


@dataclass
class IdentityReviewView:
    """Reviewer-facing bundle: prior mapping, proposed change, downstream impact."""

    conflict_id: Optional[str]
    identity_key: Dict[str, Any]
    original_mapping: Optional[Dict[str, Any]]
    proposed_mapping: Dict[str, Any]
    downstream_impact: List[Dict[str, Any]] = field(default_factory=list)
    audit_trail: List[Dict[str, Any]] = field(default_factory=list)
    evidence_disclosure: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "identity_key": dict(self.identity_key),
            "original_mapping": dict(self.original_mapping) if self.original_mapping else None,
            "proposed_mapping": dict(self.proposed_mapping),
            "downstream_impact": list(self.downstream_impact),
            "audit_trail": list(self.audit_trail),
            "evidence_disclosure": dict(self.evidence_disclosure),
        }