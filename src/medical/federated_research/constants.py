"""Versioned identifiers for synthetic federated cohort research — not clinically validated."""

from __future__ import annotations

# Approved cohort registry (Prompt 26 equivalent — versioned definitions, not live OHDSI).
APPROVED_COHORT_REGISTRY_VERSION = "medx.approved_cohorts.v1"
COHORT_IMAGING_FOLLOWUP_V1 = "synthetic_cohort_imaging_followup_v1"
COHORT_IMAGING_FOLLOWUP_V1_REVISION = "2026-01"

OUTCOME_FOLLOWUP_CT_V1 = "synthetic_outcome_followup_ct_completed_v1"
OUTCOME_FOLLOWUP_CT_V2_INCOMPATIBLE = "synthetic_outcome_followup_ct_completed_v2"

QUERY_TEMPLATE_FOLLOWUP_RATE = "Q_FOLLOWUP_OUTCOME_RATE_V1"

AGGREGATE_SCHEMA_VERSION = "federated_site_aggregate_v1"
COMBINATION_RULES_VERSION = "medx.federated_combine.v1"
RELEASE_POLICY_VERSION = "medx.federated_release.v1"

# Fixed approved slice dimensions for the synthetic demonstration.
APPROVED_DIMENSIONS_FOLLOWUP_V1 = ("cohort_revision", "outcome_definition_version")

SITE_ALPHA = "site-alpha"
SITE_BRAVO = "site-bravo"

DEFAULT_K_MIN = 5
DEFAULT_MAX_EQUIVALENT_QUERIES_PER_RUN = 3