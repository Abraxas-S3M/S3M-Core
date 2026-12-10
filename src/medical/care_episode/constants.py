"""Stable identifiers for the synthetic imaging follow-up care episode (demo06)."""

from __future__ import annotations

from pathlib import Path

from src.medical.synthetic_case.constants import DEMO06_CASE_ID, DEMO06_PATIENT_ID, DEMO06_TENANT_ID

DEMO06_IMAGING_EPISODE_ID = "episode-demo06-imaging-follow-up"
DEMO06_OVERLAP_EPISODE_ID = "episode-demo06-lab-monitoring"

DEMO06_ENCOUNTER_RAD_ID = "enc-demo06-radiology"
DEMO06_ENCOUNTER_CT_ID = "enc-demo06-ct-followup"

DEMO06_ENCOUNTER_RAD_UPSTREAM = "enc-demo06-radiology"
DEMO06_ENCOUNTER_CT_UPSTREAM = "enc-demo06-ct"

FIXTURE_FOLLOWUP_CT = (
    Path(__file__).resolve().parents[3]
    / "fixtures/medical/fhir/demo06/demo06_followup_ct.envelope.json"
)

__all__ = [
    "DEMO06_IMAGING_EPISODE_ID",
    "DEMO06_OVERLAP_EPISODE_ID",
    "DEMO06_ENCOUNTER_RAD_ID",
    "DEMO06_ENCOUNTER_CT_ID",
    "DEMO06_ENCOUNTER_RAD_UPSTREAM",
    "DEMO06_ENCOUNTER_CT_UPSTREAM",
    "FIXTURE_FOLLOWUP_CT",
    "DEMO06_CASE_ID",
    "DEMO06_PATIENT_ID",
    "DEMO06_TENANT_ID",
]