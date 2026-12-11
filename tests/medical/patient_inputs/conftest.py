"""In-memory patient_inputs engine for MX-09 tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.evidence_twin.fixtures import INTERNAL_PATIENT_VERIFIED, TENANT_ALPHA
from src.medical.patient_inputs.service import PatientInputsService, reset_patient_inputs_service_cache
from src.medical.patient_inputs.store import PatientInputsStore
from src.medical.platform_hooks import reset_audit_chain_for_tests

_PATIENT_ACTOR = "syn-patient-actor"


@pytest.fixture()
def patient_inputs_service(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[PatientInputsService]:
    monkeypatch.setenv("S3M_MEDX_PATIENT_INPUTS_DB", ":memory:")
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(tmp_path / "consent.db"))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(tmp_path / "lifecycle.db"))
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    reset_patient_inputs_service_cache()
    reset_audit_chain_for_tests()
    store = PatientInputsStore(":memory:")
    svc = PatientInputsService(store=store)
    from src.medical.patient_inputs import service as service_mod

    monkeypatch.setattr(service_mod, "get_patient_inputs_service", lambda: svc)
    consent = MedxConsentService()
    consent.create_grant(
        patient_ref=INTERNAL_PATIENT_VERIFIED,
        issuer_patient_actor_id=_PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref=_PATIENT_ACTOR,
        categories=["patient_reported_outcome", "lifestyle", "supplements", "mental_health"],
        purposes=["patient_inputs_capture", "treatment"],
    )
    consent.create_grant(
        patient_ref=INTERNAL_PATIENT_VERIFIED,
        issuer_patient_actor_id=_PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref="syn-clinician",
        categories=["patient_reported_outcome"],
        purposes=["patient_inputs_capture", "treatment"],
    )
    yield svc
    reset_medx_consent_service()
    reset_access_lifecycle_cache()
    reset_audit_chain_for_tests()
    monkeypatch.delenv("S3M_MEDX_PATIENT_INPUTS_DB", raising=False)
