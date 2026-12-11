"""Payer module test fixtures and consent grants."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.platform_hooks import reset_audit_chain_for_tests
from src.medical.payer.service import PayerService, reset_payer_service_for_tests
from src.medical.payer.store import PayerStore, reset_payer_store_for_tests
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN, resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

CLINICIAN = "care-team-radiologist"
PATIENT = "patient-demo-payer"


@pytest.fixture()
def payer_principal() -> MedxWorkflowPrincipal:
    principal = resolve_fixture_principal(CLINICIAN, MEDX_FIXTURE_DEMO_TOKEN)
    assert principal is not None
    return principal


@pytest.fixture()
def payer_service(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[PayerService]:
    db = tmp_path / "payer.db"
    lifecycle_db = tmp_path / "lifecycle.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(tmp_path / "consent.db"))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(lifecycle_db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    consent = MedxConsentService()
    for purpose in (
        "payer_prior_auth_documentation",
        "payer_crd_cards",
        "payer_dtr_populate",
        "payer_pas_submit",
        "payer_pas_stub",
        "nphies_eligibility",
        "nphies_prior_auth",
        "nphies_claim",
    ):
        consent.create_grant(
            patient_ref=PATIENT,
            issuer_patient_actor_id="patient-issuer",
            grantee_type="person",
            grantee_ref=CLINICIAN,
            categories=["care_coordination"],
            purposes=[purpose],
        )
    reset_payer_store_for_tests()
    reset_payer_service_for_tests()
    reset_audit_chain_for_tests()
    store = PayerStore(str(db))
    svc = PayerService(store=store)
    from src.medical.payer import service as service_mod

    monkeypatch.setattr(service_mod, "get_payer_service", lambda: svc)
    yield svc
    reset_payer_service_for_tests()
    reset_payer_store_for_tests()
