"""Typed mapping release contract — originals preserved; derived fields are explicit representations."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

MappingFieldStatus = Literal[
    "mapped",
    "unmapped",
    "ambiguous",
    "incompatible_units",
    "incompatible_method",
    "incompatible_code_system",
    "missing_value",
]


class ReleaseReviewState(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    ACTIVE = "active"
    SUPERSEDED = "superseded"


@dataclass(frozen=True)
class OriginalFieldSnapshot:
    """Preserved upstream coding and quantity exactly as issued."""

    code: Optional[str]
    code_namespace: Optional[str]
    label: Optional[str]
    value: Optional[float]
    unit: Optional[str]
    method: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "code_namespace": self.code_namespace,
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "method": self.method,
        }


@dataclass(frozen=True)
class MappingVerification:
    verified_by: str
    verified_at: str
    verification_method: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verified_by": self.verified_by,
            "verified_at": self.verified_at,
            "verification_method": self.verification_method,
        }


@dataclass(frozen=True)
class TerminologyMappingRule:
    rule_id: str
    site_id: str
    resource_type: str
    match_code_namespace: str
    match_code: str
    canonical_code_namespace: str
    canonical_code: str
    canonical_label: str
    unit_rule: Optional[Dict[str, Any]]
    method_rule: Optional[Dict[str, Any]]
    verification: MappingVerification


@dataclass(frozen=True)
class TerminologyMappingRelease:
    release_id: str
    release_version: str
    effective_date: str
    review_state: ReleaseReviewState
    content_note: str
    rules: tuple[TerminologyMappingRule, ...]
    contract_version: str
    registry_digest_sha256: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "release_id": self.release_id,
            "release_version": self.release_version,
            "effective_date": self.effective_date,
            "review_state": self.review_state.value,
            "content_note": self.content_note,
            "contract_version": self.contract_version,
            "registry_digest_sha256": self.registry_digest_sha256,
            "rule_ids": [r.rule_id for r in self.rules],
        }


@dataclass
class DerivedFieldRepresentation:
    """Normalized view with explicit pointer to the immutable original field."""

    derived_id: str
    revision_key: str
    resource_type: str
    patient_binding_id: str
    site_id: str
    mapping_release_id: str
    original: OriginalFieldSnapshot
    status: MappingFieldStatus
    canonical_code: Optional[str]
    canonical_code_namespace: Optional[str]
    canonical_label: Optional[str]
    canonical_value: Optional[float]
    canonical_unit: Optional[str]
    canonical_method: Optional[str]
    rule_id: Optional[str]
    verification: Optional[MappingVerification]
    detail: Dict[str, Any] = field(default_factory=dict)
    comparable_group_key: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "derived_id": self.derived_id,
            "revision_key": self.revision_key,
            "resource_type": self.resource_type,
            "patient_binding_id": self.patient_binding_id,
            "site_id": self.site_id,
            "mapping_release_id": self.mapping_release_id,
            "original": self.original.to_dict(),
            "status": self.status,
            "canonical_code": self.canonical_code,
            "canonical_code_namespace": self.canonical_code_namespace,
            "canonical_label": self.canonical_label,
            "canonical_value": self.canonical_value,
            "canonical_unit": self.canonical_unit,
            "canonical_method": self.canonical_method,
            "rule_id": self.rule_id,
            "verification": self.verification.to_dict() if self.verification else None,
            "detail": dict(self.detail),
            "comparable_group_key": self.comparable_group_key,
        }


@dataclass
class DryRunComparisonReport:
    candidate_release_id: str
    baseline_release_id: Optional[str]
    newly_comparable: List[Dict[str, Any]]
    ceased_comparable: List[Dict[str, Any]]
    unchanged_comparable: List[Dict[str, Any]]
    status_changes: List[Dict[str, Any]]
    baseline_impacts: List[Dict[str, Any]]
    forecast_impacts: List[Dict[str, Any]]
    research_impacts: List[Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_release_id": self.candidate_release_id,
            "baseline_release_id": self.baseline_release_id,
            "newly_comparable": list(self.newly_comparable),
            "ceased_comparable": list(self.ceased_comparable),
            "unchanged_comparable": list(self.unchanged_comparable),
            "status_changes": list(self.status_changes),
            "baseline_impacts": list(self.baseline_impacts),
            "forecast_impacts": list(self.forecast_impacts),
            "research_impacts": list(self.research_impacts),
        }