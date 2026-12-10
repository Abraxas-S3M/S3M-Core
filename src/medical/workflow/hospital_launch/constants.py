"""Stable identifiers for synthetic hospital launch rehearsal."""

from __future__ import annotations

SYNTHETIC_LABEL = "SYNTHETIC_HOSPITAL_EHR_LAUNCH"
SESSION_COOKIE = "medx_hospital_session"
IDP_COOKIE = "medx_hospital_idp"
DEFAULT_FHIR_ISS = "https://ehr.sim.local/fhir"

# SMART scopes simulated in this task (subset documented in MEDX_HOSPITAL_LAUNCH.md).
SMART_SCOPES_SIMULATED = (
    "launch",
    "launch/patient",
    "launch/encounter",
    "openid",
    "fhirUser",
)