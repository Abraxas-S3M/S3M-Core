"""Isolated literature service fixtures."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.literature.knowledge_port import FixtureKnowledgeConnector
from src.medical.literature.service import LiteratureService, reset_literature_service_for_tests
from src.medical.literature.store import LiteratureStore, reset_literature_store_for_tests
from src.medical.platform_hooks import reset_audit_chain_for_tests
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN, resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

CLINICIAN = "care-team-radiologist"
PATIENT = "patient-demo-literature"


@pytest.fixture()
def literature_principal() -> MedxWorkflowPrincipal:
    principal = resolve_fixture_principal(CLINICIAN, MEDX_FIXTURE_DEMO_TOKEN)
    assert principal is not None
    return principal


@pytest.fixture()
def literature_service(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[LiteratureService]:
    db = tmp_path / "literature.db"
    lifecycle_db = tmp_path / "lifecycle.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(tmp_path / "consent.db"))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(lifecycle_db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    MedxConsentService().create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id="patient-issuer",
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["care_coordination"],
        purposes=["literature_intelligence"],
    )
    reset_literature_store_for_tests()
    reset_literature_service_for_tests()
    reset_audit_chain_for_tests()
    store = LiteratureStore(str(db))
    svc = LiteratureService(store=store, connector=FixtureKnowledgeConnector())
    from src.medical.literature import service as service_mod

    monkeypatch.setattr(service_mod, "get_literature_service", lambda: svc)
    yield svc
    reset_literature_service_for_tests()
    reset_literature_store_for_tests()
