"""Minimal versioned cohort definition fixture for synthetic T2D outcomes study."""

from __future__ import annotations

from src.medical.cohort.constants import SYNTHETIC_PROFILE_SITE_ALPHA
from src.medical.cohort.models import CohortDefinitionBody, ObservationEventRef, TimeWindowSpec
from src.medical.cohort.synthetic_datasets import CANONICAL_T2D_INDEX_CONCEPT


def minimal_t2d_cohort_body(*, study_purpose: str) -> CohortDefinitionBody:
    return CohortDefinitionBody(
        study_purpose=study_purpose,
        approved_event=ObservationEventRef(
            concept_id=CANONICAL_T2D_INDEX_CONCEPT,
            display="Type 2 diabetes mellitus",
        ),
        inclusion_rules=(
            {
                "label": "adults_18_plus",
                "expr": {"type": "age_gte", "years": 18},
            },
            {
                "label": "index_event_present",
                "expr": {
                    "type": "event_occurs",
                    "concept_id": CANONICAL_T2D_INDEX_CONCEPT,
                },
            },
        ),
        exclusion_rules=(
            {
                "label": "exclude_when_hba1c_absent",
                "expr": {"type": "field_present", "field": "hba1c_baseline"},
            },
        ),
        time_window=TimeWindowSpec(start_offset_days=0, end_offset_days=365),
        required_data_completeness=("hba1c_baseline", "index_event_concept_id"),
        outcome_definition={
            "type": "binary",
            "field": "outcome_observed",
            "label": "glycemic outcome observed within window",
        },
        permitted_aggregate_measures=(
            "count_eligible",
            "count_outcome_observed",
            "mean_hba1c_baseline",
        ),
        declarative_query={
            "dialect": "medx_cohort_dsl_v1",
            "aggregate_measures": [
                "count_eligible",
                "count_outcome_observed",
                "mean_hba1c_baseline",
            ],
            "root": {
                "type": "and",
                "operands": [
                    {"type": "age_gte", "years": 18},
                    {
                        "type": "event_occurs",
                        "concept_id": CANONICAL_T2D_INDEX_CONCEPT,
                    },
                    {"type": "field_present", "field": "hba1c_baseline"},
                ],
            },
        },
    )


DEFAULT_COMPATIBLE_PROFILE = SYNTHETIC_PROFILE_SITE_ALPHA