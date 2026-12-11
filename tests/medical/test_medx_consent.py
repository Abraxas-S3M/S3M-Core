"""MX-07 patient consent engine — deny default, revocation, purpose separation, access log."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.access_lifecycle.consent_enforcement import decide
from src.medical.access_lifecycle.consent_models import ConsentOutcome
from src.medical.access_lifecycle.consent_repository import MedxConsentGrantRepository
from src.medical.access_lifecycle.consent_service import (
    MedxConsentService,
    reset_medx_consent_service,
)
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.demo_app import create_medx_demo_app
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal

PATIENT = "patient-demo-alex"
PATIENT_ACTOR = "demo-patient-alex"
CLINICIAN = "demo-clinician"


@pytest.fixture()
def consent_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "consent.sqlite3"
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(db))
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    yield db
    reset_medx_consent_service()
    reset_access_lifecycle_cache()


@pytest.fixture()
def consent_svc(consent_db: Path) -> MedxConsentService:
    return MedxConsentService(
        consent_repo=MedxConsentGrantRepository(),
    )


def _clinician() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id=CLINICIAN,
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset({PATIENT}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )


def test_deny_by_default(consent_svc: MedxConsentService) -> None:
    decision = decide(_clinician(), PATIENT, "clinical", "treatment")
    assert decision.outcome == ConsentOutcome.DENY
    assert decision.reason == "no_consent_grant"


def test_treatment_grant_permits_and_logs(consent_svc: MedxConsentService) -> None:
    consent_svc.create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id=PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["clinical"],
        purposes=["treatment"],
    )
    repo = MedxConsentGrantRepository()
    decision = decide(_clinician(), PATIENT, "clinical", "treatment", repo=repo)
    assert decision.allowed
    logs = repo.list_access_log(PATIENT)
    assert len(logs) == 1
    assert logs[0].accessor_actor_id == CLINICIAN
    assert logs[0].category == "clinical"


def test_revocation_takes_effect_immediately(consent_svc: MedxConsentService) -> None:
    created = consent_svc.create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id=PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["clinical"],
        purposes=["treatment"],
    )
    consent_svc.revoke_grant(
        grant_id=created["grant_id"],
        patient_ref=PATIENT,
        issuer_patient_actor_id=PATIENT_ACTOR,
    )
    decision = decide(_clinician(), PATIENT, "clinical", "treatment")
    assert not decision.allowed
    assert decision.reason in {"no_consent_grant", "category_or_purpose_not_granted"}


def test_research_not_satisfied_by_treatment_grant(consent_svc: MedxConsentService) -> None:
    consent_svc.create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id=PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["clinical"],
        purposes=["treatment"],
    )
    decision = decide(_clinician(), PATIENT, "clinical", "research")
    assert not decision.allowed
    assert decision.reason == "research_purpose_not_covered"


def test_sud_part2_requires_explicit_grant(consent_svc: MedxConsentService) -> None:
    consent_svc.create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id=PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["clinical"],
        purposes=["treatment"],
    )
    decision = decide(_clinician(), PATIENT, "sud_part2", "treatment")
    assert not decision.allowed
    assert decision.reason == "sud_part2_consent_required"


def test_fhir_consent_export(consent_svc: MedxConsentService) -> None:
    created = consent_svc.create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id=PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["labs"],
        purposes=["treatment"],
    )
    fhir = consent_svc.fhir_consent_export(created["grant_id"])
    assert fhir["resourceType"] == "Consent"
    assert fhir["id"] == created["grant_id"]


def test_consent_api_and_require_consent_hook(consent_db: Path) -> None:
    app = create_medx_demo_app()
    client = TestClient(app)
    patient_headers = {
        FIXTURE_ACTOR_HEADER: PATIENT_ACTOR,
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    clinician_headers = {
        FIXTURE_ACTOR_HEADER: CLINICIAN,
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    denied = client.get(
        "/api/medx/workflow/patient-companion/consent/protected/access-check",
        params={"patient_id": PATIENT},
        headers=clinician_headers,
    )
    assert denied.status_code == 403
    grant_resp = client.post(
        f"/api/medx/workflow/patient-companion/consent/grants?patient_id={PATIENT}",
        headers=patient_headers,
        json={
            "grantee_type": "person",
            "grantee_ref": CLINICIAN,
            "categories": ["clinical"],
            "purposes": ["treatment"],
        },
    )
    assert grant_resp.status_code == 200
    allowed = client.get(
        "/api/medx/workflow/patient-companion/consent/protected/access-check",
        params={"patient_id": PATIENT},
        headers=clinician_headers,
    )
    assert allowed.status_code == 200
    assert allowed.json()["allowed"] is True
    strings = client.get(
        "/api/medx/workflow/patient-companion/consent/strings",
        params={"locale": "ar"},
    )
    assert strings.status_code == 200
    assert "وهمي" in strings.json()["banner"]
