"""Versioned identifiers for synthetic MEDX forecast rehearsal — not clinically validated."""

from __future__ import annotations

# Clearly labeled simulated outcome; no clinical recommendations derived from score.
SYNTHETIC_FORECAST_TARGET = "synthetic_simulated_hba1c_band_v1"
SYNTHETIC_OUTCOME_DEFINITION_ID = "synthetic_outcome_hba1c_above_reference_v1"
SYNTHETIC_COHORT_ID = "synthetic_cohort_medx_forecast_demo_v1"
FIXED_HORIZON_DAYS = 90

DEFAULT_PRODUCER_ID = "medx.synthetic_deterministic_predictor"
DEFAULT_PRODUCER_VERSION = "1.0.0"
DEFAULT_POLICY_VERSION = "medx.forecast_policy.v1"

HBA1C_LOINC = "4548-4"
REFERENCE_BAND_UPPER = 7.0  # Outcome definition only; not surfaced as clinical action.