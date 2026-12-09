"""Versioned federated research envelopes — coordinator-visible shapes only."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Set

from pydantic import BaseModel, Field, field_validator

from src.medical.federated_research.constants import AGGREGATE_SCHEMA_VERSION

# Fields that must never appear in coordinator-visible envelopes (row-level / identity leaks).
FORBIDDEN_ENVELOPE_KEYS: Set[str] = {
    "patient_id",
    "patient_ids",
    "row",
    "rows",
    "source_excerpt",
    "excerpt",
    "batch_log",
    "diagnostic_log",
    "raw_records",
    "mrn",
}


class SiteRunStatus(str, Enum):
    COMPLETED = "completed"
    SUPPRESSED = "suppressed"
    INCOMPLETE = "incomplete"
    UNAVAILABLE = "unavailable"
    AUTHORIZATION_DENIED = "authorization_denied"


class CoverageMetadata(BaseModel):
    eligible_patients: Optional[int] = None
    observed_outcomes: Optional[int] = None
    not_yet_due: Optional[int] = None
    follow_up_incomplete: Optional[int] = None
    denominator_comparable: bool = True
    coverage_note: Optional[str] = None


class CompatibilityMetadata(BaseModel):
    combination_group: str
    outcome_definition_version: str
    cohort_revision: str
    combinable_with_peer: bool = True
    incompatibility_reason: Optional[str] = None


class ProvenanceMetadata(BaseModel):
    site_executor_version: str = "1.0.0"
    query_template_id: str
    release_policy_version: str
    executed_at: str
    grant_id: Optional[str] = None


class FederatedSiteAggregateV1(BaseModel):
    schema_version: str = Field(default=AGGREGATE_SCHEMA_VERSION)
    site_id: str
    run_id: str
    approved_cohort_id: str
    approved_cohort_revision: str
    outcome_definition_version: str
    data_checkpoint: str
    compatibility: CompatibilityMetadata
    coverage: CoverageMetadata
    status: SiteRunStatus
    aggregates: Dict[str, Any] = Field(default_factory=dict)
    provenance: ProvenanceMetadata
    diagnostic_suppressed: bool = True

    @field_validator("schema_version")
    @classmethod
    def _schema_must_match(cls, value: str) -> str:
        if value != AGGREGATE_SCHEMA_VERSION:
            raise ValueError(f"unsupported aggregate schema {value!r}")
        return value


def assert_coordinator_safe_envelope(payload: Dict[str, Any]) -> List[str]:
    """Return list of policy violations if envelope leaks forbidden fields."""
    violations: List[str] = []

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for key, val in obj.items():
                lowered = str(key).lower()
                if lowered in FORBIDDEN_ENVELOPE_KEYS or lowered.endswith("_patient_id"):
                    violations.append(f"forbidden key at {path}.{key}")
                walk(val, f"{path}.{key}")
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                walk(item, f"{path}[{idx}]")

    walk(payload, "envelope")
    if payload.get("schema_version") != AGGREGATE_SCHEMA_VERSION:
        violations.append("schema_version missing or not federated_site_aggregate_v1")
    return violations


def redact_site_diagnostics_for_export(envelope: Dict[str, Any]) -> Dict[str, Any]:
    """Strip any diagnostic keys before coordinator persistence."""
    out = dict(envelope)
    for key in list(out.keys()):
        if key.startswith("diagnostic_") and key != "diagnostic_suppressed":
            out.pop(key, None)
    out["diagnostic_suppressed"] = True
    return out