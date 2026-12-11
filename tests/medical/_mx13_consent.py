"""Shared synthetic consent grants for MX-13 service tests."""

from __future__ import annotations

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache


def seed_clinician_care_coordination(
    *,
    db_path: str,
    clinician_actor: str = "demo-clinician",
    patient_refs: tuple[str, ...],
) -> None:
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    svc = MedxConsentService()
    for patient in patient_refs:
        svc.create_grant(
            patient_ref=patient,
            issuer_patient_actor_id=f"{patient}-issuer",
            grantee_type="person",
            grantee_ref=clinician_actor,
            categories=["clinical"],
            purposes=["care_coordination", "treatment"],
        )
