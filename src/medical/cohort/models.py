"""Cohort definition and run records — versioned, approval-gated research artifacts."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Dict, List, Optional


class ApprovalStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    RETIRED = "retired"
    SUPERSEDED = "superseded"


@dataclass(frozen=True)
class ObservationEventRef:
    """Approved index event or observation concept for cohort entry."""

    concept_id: str
    display: str

    def to_dict(self) -> Dict[str, Any]:
        return {"concept_id": self.concept_id, "display": self.display}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ObservationEventRef:
        return cls(concept_id=str(data["concept_id"]), display=str(data.get("display") or ""))


@dataclass(frozen=True)
class TimeWindowSpec:
    """Bounded observation window relative to index event — unbounded windows rejected at validation."""

    start_offset_days: int
    end_offset_days: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start_offset_days": self.start_offset_days,
            "end_offset_days": self.end_offset_days,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TimeWindowSpec:
        return cls(
            start_offset_days=int(data["start_offset_days"]),
            end_offset_days=int(data["end_offset_days"]),
        )


@dataclass(frozen=True)
class CohortDefinitionBody:
    """Immutable body fields hashed into each definition version."""

    study_purpose: str
    approved_event: ObservationEventRef
    inclusion_rules: tuple[Dict[str, Any], ...]
    exclusion_rules: tuple[Dict[str, Any], ...]
    time_window: TimeWindowSpec
    required_data_completeness: tuple[str, ...]
    outcome_definition: Dict[str, Any]
    permitted_aggregate_measures: tuple[str, ...]
    declarative_query: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "study_purpose": self.study_purpose,
            "approved_event": self.approved_event.to_dict(),
            "inclusion_rules": list(self.inclusion_rules),
            "exclusion_rules": list(self.exclusion_rules),
            "time_window": self.time_window.to_dict(),
            "required_data_completeness": list(self.required_data_completeness),
            "outcome_definition": dict(self.outcome_definition),
            "permitted_aggregate_measures": list(self.permitted_aggregate_measures),
            "declarative_query": dict(self.declarative_query),
        }

    def canonical_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=True, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class CohortDefinitionRecord:
    definition_id: str
    version: int
    tenant_id: str
    study_identity_id: str
    author_actor_id: str
    reviewer_actor_id: Optional[str]
    approval_status: ApprovalStatus
    compatible_data_profile_version: str
    body: CohortDefinitionBody
    superseded_by_version: Optional[int]
    created_at: str
    contract_version: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "definition_id": self.definition_id,
            "version": self.version,
            "tenant_id": self.tenant_id,
            "study_identity_id": self.study_identity_id,
            "author_actor_id": self.author_actor_id,
            "reviewer_actor_id": self.reviewer_actor_id,
            "approval_status": self.approval_status.value,
            "compatible_data_profile_version": self.compatible_data_profile_version,
            "body": self.body.to_dict(),
            "superseded_by_version": self.superseded_by_version,
            "created_at": self.created_at,
            "contract_version": self.contract_version,
        }


@dataclass(frozen=True)
class CaseClassification:
    synthetic_case_id: str
    eligibility: str
    reasons: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CohortRunResult:
    aggregates: Dict[str, Any]
    denominator_eligible: int
    incomplete_follow_up_count: int
    suppressed_fields: List[str]
    coverage: Dict[str, Any]
    missing_data_summary: Dict[str, int]
    case_classifications: tuple[CaseClassification, ...]
    comparability_warnings: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "aggregates": self.aggregates,
            "denominator_eligible": self.denominator_eligible,
            "incomplete_follow_up_count": self.incomplete_follow_up_count,
            "suppressed_fields": self.suppressed_fields,
            "coverage": self.coverage,
            "missing_data_summary": self.missing_data_summary,
            "trial_inspection": [
                {
                    "synthetic_case_id": c.synthetic_case_id,
                    "eligibility": c.eligibility,
                    "reasons": list(c.reasons),
                }
                for c in self.case_classifications
            ],
            "comparability_warnings": list(self.comparability_warnings),
            "note": "Patient-level source rows remain at originating site; trial_inspection is aggregate metadata only.",
        }


@dataclass(frozen=True)
class CohortRunRecord:
    run_id: str
    definition_id: str
    definition_version: int
    tenant_id: str
    site_id: str
    data_checkpoint_id: str
    trial_mode: bool
    result: CohortRunResult
    executed_at: str
    executed_by_actor_id: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "definition_id": self.definition_id,
            "definition_version": self.definition_version,
            "tenant_id": self.tenant_id,
            "site_id": self.site_id,
            "data_checkpoint_id": self.data_checkpoint_id,
            "trial_mode": self.trial_mode,
            "result": self.result.to_dict(),
            "executed_at": self.executed_at,
            "executed_by_actor_id": self.executed_by_actor_id,
        }