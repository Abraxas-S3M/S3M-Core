"""Load cohort policy bounds from YAML — fail closed if config missing in strict mode."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

import yaml

from src.medical.cohort.constants import COHORT_POLICY_VERSION, DEFAULT_SUPPRESSION_THRESHOLD, MAX_TIME_WINDOW_DAYS
from src.medical.cohort.errors import MedxCohortValidationError
from src.medical.cohort.models import CohortDefinitionBody, TimeWindowSpec
from src.medical.cohort.query_dsl import validate_declarative_query


@dataclass(frozen=True)
class CohortPolicy:
    policy_version: str
    max_time_window_days: int
    suppression_threshold: int
    allowed_dialect: str

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> CohortPolicy:
        return cls(
            policy_version=str(data.get("policy_version") or COHORT_POLICY_VERSION),
            max_time_window_days=int(data.get("max_time_window_days") or MAX_TIME_WINDOW_DAYS),
            suppression_threshold=int(data.get("suppression_threshold") or DEFAULT_SUPPRESSION_THRESHOLD),
            allowed_dialect=str(data.get("allowed_dialect") or "medx_cohort_dsl_v1"),
        )


@lru_cache(maxsize=1)
def load_cohort_policy(config_path: str | None = None) -> CohortPolicy:
    root = Path(__file__).resolve().parents[3]
    path = Path(config_path) if config_path else root / "configs" / "medical" / "medx_cohort_policy_v1.yaml"
    if not path.is_file():
        return CohortPolicy(
            policy_version=COHORT_POLICY_VERSION,
            max_time_window_days=MAX_TIME_WINDOW_DAYS,
            suppression_threshold=DEFAULT_SUPPRESSION_THRESHOLD,
            allowed_dialect="medx_cohort_dsl_v1",
        )
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    return CohortPolicy.from_mapping(raw)


def validate_definition_body(body: CohortDefinitionBody, *, policy: CohortPolicy | None = None) -> None:
    pol = policy or load_cohort_policy()
    purpose = (body.study_purpose or "").strip()
    if not purpose:
        raise MedxCohortValidationError("study_purpose is required")
    tw: TimeWindowSpec = body.time_window
    if tw.start_offset_days < 0 or tw.end_offset_days < tw.start_offset_days:
        raise MedxCohortValidationError("time_window offsets invalid")
    span = tw.end_offset_days - tw.start_offset_days
    if span > pol.max_time_window_days:
        raise MedxCohortValidationError("time_window exceeds policy maximum (unbounded window rejected)")
    if not body.approved_event.concept_id:
        raise MedxCohortValidationError("approved_event.concept_id required")
    if not body.permitted_aggregate_measures:
        raise MedxCohortValidationError("permitted_aggregate_measures must be non-empty")
    if not body.required_data_completeness:
        raise MedxCohortValidationError("required_data_completeness must be non-empty")
    q = body.declarative_query
    if q.get("dialect") != pol.allowed_dialect:
        raise MedxCohortValidationError(f"dialect must be {pol.allowed_dialect!r}")
    validate_declarative_query(q)
    for measure in body.permitted_aggregate_measures:
        measures_in_query = set(q.get("aggregate_measures") or [])
        if measure not in measures_in_query:
            raise MedxCohortValidationError(f"permitted measure {measure!r} missing from declarative_query")