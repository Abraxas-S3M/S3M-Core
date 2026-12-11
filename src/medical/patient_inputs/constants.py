"""Synthetic identifiers for patient-reported evidence feeds (MX-09)."""

from __future__ import annotations

FEED_PATIENT_INPUTS = "feed-patient-self-report"
SOURCE_NAMESPACE = "medx.patient_inputs"
DRAFT_NOTICE = "DRAFT — clinician review required"

# Instrument licence posture for validated screeners (synthetic engineering labels).
INSTRUMENT_LICENCE = {
    "phq9": {"instrument_id": "PHQ-9", "licence_status": "public_domain_synthetic"},
    "gad7": {"instrument_id": "GAD-7", "licence_status": "public_domain_synthetic"},
    "symptom_diary": {"instrument_id": "custom-symptom-diary", "licence_status": "site_defined_synthetic"},
}
