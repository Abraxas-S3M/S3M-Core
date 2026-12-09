"""Cohort policy constants — bounded windows and suppression defaults."""

from __future__ import annotations

CONTRACT_VERSION = "s3m.medx.cohort_definition.v1"
COHORT_POLICY_VERSION = "medx_cohort_policy_v1"
ATLAS3_ADAPTER_ID = "atlas3_local"

# Maximum inclusive observation window length (mission: reject unbounded windows).
MAX_TIME_WINDOW_DAYS = 3650

# Small-cell suppression threshold for aggregate reporting at research sites.
DEFAULT_SUPPRESSION_THRESHOLD = 5

# Synthetic data profile versions shipped for cross-site comparability tests.
SYNTHETIC_PROFILE_SITE_ALPHA = "synthetic_profile_v1_site_alpha"
SYNTHETIC_PROFILE_SITE_BETA = "synthetic_profile_v1_site_beta"