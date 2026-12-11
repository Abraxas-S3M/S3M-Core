"""Synthetic identifiers and labels for MEDX e2e journeys (MX-34)."""

from __future__ import annotations

DRAFT_CLINICIAN_REVIEW = "DRAFT — clinician review required"

JOURNEY_A_PATIENT = "syn-member-alpha"
JOURNEY_A_UNIT = "unit-bravo"
JOURNEY_A_TENANT = "synthetic-tenant-a"

JOURNEY_B_PATIENT = "e2e-t2d-pgx-synthetic-001"
JOURNEY_B_TENANT = "synthetic-tenant-a"

JOURNEY_C_PATIENT = "e2e-lung-nodule-synthetic-001"

JOURNEY_D_PATIENT = "patient-genomics-primary"

# Verbatim synthetic CT — no real patient identifiers.
JOURNEY_C_REPORT_TEXT = (
    "SYNTHETIC CT — NOT FOR CLINICAL USE. Indeterminate 8 mm right upper lobe pulmonary nodule. "
    "Recommend follow-up CT in 3 months per Fleischner criteria."
)
