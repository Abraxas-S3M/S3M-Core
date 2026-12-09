"""MEDX patient companion constants — synthetic demo only, not clinical workflow truth."""

from __future__ import annotations

# PET / baseline source namespace for patient-entered home readings and diary-linked obs.
SOURCE_PATIENT_COMPANION = "medx.patient_companion"

# Demo binding key — maps fixture actor to seeded patient row (never from browser patient_id).
VERIFIED_BINDING_DEMO = "medx-companion-demo-binding-v1"

DEMO_PATIENT_ACTOR_ID = "synthetic-patient-demo"

# Evidence roles surfaced in PET payloads and clinician timeline (provenance separation).
EVIDENCE_ROLE_PATIENT_SUBMISSION = "patient_submission"
EVIDENCE_ROLE_DEVICE_MEASUREMENT = "device_measurement"
EVIDENCE_ROLE_CLINIC_OBSERVATION = "clinic_observation"
EVIDENCE_ROLE_REVIEWER_INTERPRETATION = "reviewer_interpretation"

CONTRIBUTION_SYMPTOM_DIARY = "symptom_diary"
CONTRIBUTION_HOME_MEASUREMENT = "home_measurement"
CONTRIBUTION_CORRECTION = "correction"

REVIEW_PENDING = "pending_review"
REVIEW_ACCEPTED = "accepted"
REVIEW_REJECTED = "rejected"
REVIEW_DISCREPANCY = "discrepancy_noted"

SUBMISSION_RECEIVED = "received"
SUBMISSION_VALIDATION_FAILED = "validation_failed"

# LOINC HbA1c for synthetic home glucose companion demo (matches personal baseline policy).
HOME_MEASUREMENT_LOINC_HBA1C = "4548-4"
COMPATIBLE_HBA1C_UNITS = frozenset({"%", "mmol/mol"})