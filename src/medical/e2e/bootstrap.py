"""Consent and env bootstrap for offline MX-34 demo runs."""

from __future__ import annotations

import os
from pathlib import Path

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.e2e.constants import JOURNEY_A_PATIENT, JOURNEY_B_PATIENT, JOURNEY_C_PATIENT
from src.medical.genomics.constants import PATIENT_GENOMICS_PRIMARY
from src.medical.platform_hooks import grant_consent, reset_audit_chain_for_tests

_PATIENT_ACTOR = "e2e-patient-actor"


def ensure_e2e_consent_grants(*, data_root: Path | None = None) -> None:
    """Idempotent synthetic consent for CLI/demo (not a substitute for production consent UX)."""
    if data_root is not None:
        data_root.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(data_root / "lifecycle.db"))
        os.environ.setdefault("S3M_MEDX_CONSENT_DB", str(data_root / "consent.db"))
        os.environ.setdefault("S3M_MEDX_PLATFORM_AUDIT_DB", str(data_root / "audit.db"))
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    reset_audit_chain_for_tests()
    grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic",
        category="care_coordination",
        purpose="military_health",
    )
    grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic",
        category="clinical",
        purpose="care_coordination",
    )
    grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic",
        category="clinical",
        purpose="genomics_review",
    )
    consent = MedxConsentService()
    patients = (
        JOURNEY_A_PATIENT,
        JOURNEY_B_PATIENT,
        JOURNEY_C_PATIENT,
        PATIENT_GENOMICS_PRIMARY,
    )
    patient_categories = [
        "patient_reported_outcome",
        "lifestyle",
        "supplements",
        "mental_health",
        "clinical",
    ]
    patient_purposes = [
        "patient_inputs_capture",
        "treatment",
        "care_coordination",
        "literature_intelligence",
    ]
    for patient_ref in patients:
        consent.create_grant(
            patient_ref=patient_ref,
            issuer_patient_actor_id=_PATIENT_ACTOR,
            grantee_type="person",
            grantee_ref=_PATIENT_ACTOR,
            categories=patient_categories,
            purposes=patient_purposes,
        )
        consent.create_grant(
            patient_ref=patient_ref,
            issuer_patient_actor_id=_PATIENT_ACTOR,
            grantee_type="person",
            grantee_ref="e2e-clinician",
            categories=["patient_reported_outcome", "clinical", "care_coordination"],
            purposes=patient_purposes,
        )
