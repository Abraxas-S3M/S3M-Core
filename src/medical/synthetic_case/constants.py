"""Stable identifiers for the demo06 authoritative synthetic MEDX case."""

from __future__ import annotations

from pathlib import Path

from src.medical.fhir.workflow import (
    DEMO06_FINDING_ID as FHIR_INTAKE_FINDING_ID,
    DEMO06_OBLIGATION_ID as FHIR_INTAKE_OBLIGATION_ID,
    DEMO06_PATIENT_BINDING,
)

DEMO06_CASE_ID = "demo06-synthetic-case"
DEMO06_TENANT_ID = "synthetic-tenant-a"
DEMO06_PATIENT_ID = DEMO06_PATIENT_BINDING
DEMO06_SOURCE_ADAPTER = "medplum_synthetic_staging"
DEMO06_SOURCE_NAMESPACE = "urn:medx:intake:medplum-staging"
DEMO06_RAD_UPSTREAM_ID = "rad-demo-06"

# Durable workflow finding in the PET profile store (authoritative clinician citations).
WORKFLOW_FINDING_ID = "finding-demo06-pulm-nodule"
FHIR_SIDE_FINDING_ID = FHIR_INTAKE_FINDING_ID
FHIR_SIDE_OBLIGATION_ID = FHIR_INTAKE_OBLIGATION_ID

DEMO06_IMPACT_ID = "impact-demo06-amend-001"
DEMO06_FOLLOWUP_RESULT_ID = "result-demo06-ct-review"
DEMO06_FOLLOWUP_REVIEW_ID = "review-demo06-ct-close"
DEMO06_CHECKPOINT_LABEL = "pre_amendment_closed_obligation"

FIXTURE_ORIGINAL = (
    Path(__file__).resolve().parents[3] / "fixtures/medical/fhir/demo06/demo06_original.envelope.json"
)
FIXTURE_AMENDED = (
    Path(__file__).resolve().parents[3] / "fixtures/medical/fhir/demo06/demo06_amended.envelope.json"
)

HANDOFF_CONSUMERS = (
    "pet_source_revision",
    "workflow_finding",
    "follow_up_obligation",
    "case_ledger",
    "persistence_delivery",
    "change_brief_compat",
)