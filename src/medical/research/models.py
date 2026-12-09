"""Research study run domain models — manifests, states, and metric evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class StudyPurpose(str, Enum):
    """Authorization scope for research workspace runs (Prompt 26 reuse)."""

    COHORT_COMPLETENESS = "cohort_completeness_assessment"
    FORECAST_PERFORMANCE = "aggregate_forecast_performance_evaluation"


class StudyRunState(str, Enum):
    DRAFT = "draft"
    VALIDATION_FAILED = "validation_failed"
    REVIEWED = "reviewed"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


class ValidationFailureCode(str, Enum):
    EXPIRED_STUDY_APPROVAL = "expired_study_approval"
    INPUT_VERSION_UNAVAILABLE = "input_version_unavailable"
    POLICY_MISMATCH = "policy_mismatch"
    CODE_VERSION_MISMATCH = "code_version_mismatch"
    DIGEST_MISMATCH = "digest_mismatch"
    SHAPE_VALIDATION_FAILED = "shape_validation_failed"
    MISSING_SITE_PARTICIPATION = "missing_site_participation"
    EXPORT_DENIED = "export_denied"


@dataclass(frozen=True)
class AggregateInputRef:
    """Pointer to a federated aggregate cell — counts only, no patient identifiers."""

    aggregate_id: str
    version: str
    digest: str
    site_id: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "aggregate_id": self.aggregate_id,
            "version": self.version,
            "digest": self.digest,
            "site_id": self.site_id,
        }


@dataclass(frozen=True)
class SiteParticipation:
    site_id: str
    participated: bool
    checkpoint_id: str
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "site_id": self.site_id,
            "participated": self.participated,
            "checkpoint_id": self.checkpoint_id,
            "note": self.note,
        }


@dataclass(frozen=True)
class DataCheckpointRef:
    checkpoint_id: str
    recorded_at: str
    label: str

    def to_dict(self) -> Dict[str, Any]:
        return {"checkpoint_id": self.checkpoint_id, "recorded_at": self.recorded_at, "label": self.label}


@dataclass(frozen=True)
class SoftwareEnvironment:
    python_version: str
    workspace_module_version: str
    repository_sha: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "python_version": self.python_version,
            "workspace_module_version": self.workspace_module_version,
            "repository_sha": self.repository_sha,
        }


@dataclass
class MetricEvidence:
    """Single metric with denominator and completion metadata for reviewer inspection."""

    metric_id: str
    headline_value: Optional[float]
    denominator: int
    numerator: int
    completion_state: str
    missing_data_limitation: Optional[str] = None
    policy_suppressed: bool = False
    suppression_reason: Optional[str] = None
    evidence_notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "headline_value": self.headline_value,
            "denominator": self.denominator,
            "numerator": self.numerator,
            "completion_state": self.completion_state,
            "missing_data_limitation": self.missing_data_limitation,
            "policy_suppressed": self.policy_suppressed,
            "suppression_reason": self.suppression_reason,
            "evidence_notes": self.evidence_notes,
        }


@dataclass
class StudyRunManifest:
    """Immutable reproducibility record once a run reaches reviewed state."""

    manifest_schema_version: str
    run_id: str
    study_purpose: StudyPurpose
    study_approval_id: str
    approved_cohort_version: str
    cohort_approval_id: str
    input_aggregates: List[AggregateInputRef]
    site_participation: List[SiteParticipation]
    data_checkpoints: List[DataCheckpointRef]
    analysis_code_version: str
    metric_definitions_version: str
    policy_version: str
    parameters: Dict[str, Any]
    software_environment: SoftwareEnvironment
    initiated_by: str
    reviewed_by: Optional[str]
    prior_run_id: Optional[str] = None
    input_change_summary: Optional[List[Dict[str, Any]]] = None
    resume_token: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "manifest_schema_version": self.manifest_schema_version,
            "run_id": self.run_id,
            "study_purpose": self.study_purpose.value,
            "study_approval_id": self.study_approval_id,
            "approved_cohort_version": self.approved_cohort_version,
            "cohort_approval_id": self.cohort_approval_id,
            "input_aggregates": [a.to_dict() for a in self.input_aggregates],
            "site_participation": [s.to_dict() for s in self.site_participation],
            "data_checkpoints": [c.to_dict() for c in self.data_checkpoints],
            "analysis_code_version": self.analysis_code_version,
            "metric_definitions_version": self.metric_definitions_version,
            "policy_version": self.policy_version,
            "parameters": dict(self.parameters),
            "software_environment": self.software_environment.to_dict(),
            "initiated_by": self.initiated_by,
            "reviewed_by": self.reviewed_by,
            "prior_run_id": self.prior_run_id,
            "input_change_summary": self.input_change_summary,
            "resume_token": self.resume_token,
            "synthetic_non_identifying": True,
        }


@dataclass
class StudyRunRecord:
    run_id: str
    tenant_id: str
    state: StudyRunState
    manifest: StudyRunManifest
    numerical_output: Dict[str, Any] = field(default_factory=dict)
    metrics: List[MetricEvidence] = field(default_factory=list)
    validation_errors: List[Dict[str, Any]] = field(default_factory=list)
    shape_valid: bool = False
    interrupted: bool = False
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "state": self.state.value,
            "manifest": self.manifest.to_dict(),
            "numerical_output": self.numerical_output,
            "metrics": [m.to_dict() for m in self.metrics],
            "validation_errors": self.validation_errors,
            "shape_valid": self.shape_valid,
            "interrupted": self.interrupted,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }