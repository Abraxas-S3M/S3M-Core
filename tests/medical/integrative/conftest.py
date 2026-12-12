"""Integrative module test fixtures (synthetic consent + isolated DB paths)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.integrative.service import IntegrativeService, reset_integrative_service_for_tests
from src.medical.integrative.sources import FakeKnowledgeSearch, IntegrativeSourceAggregator
from src.medical.integrative.knowledge import reset_integrative_knowledge_for_tests
from src.medical.integrative.knowledge.store import IntegrativeKnowledgeStore
from src.medical.integrative.store import reset_integrative_store_for_tests
from src.medical.platform_hooks import reset_audit_chain_for_tests
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN, resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

CLINICIAN = "care-team-radiologist"


@pytest.fixture()
def integrative_principal() -> MedxWorkflowPrincipal:
    principal = resolve_fixture_principal(CLINICIAN, MEDX_FIXTURE_DEMO_TOKEN)
    assert principal is not None
    return principal


@pytest.fixture()
def integrative_service(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[IntegrativeService]:
    db = tmp_path / "integrative.db"
    lifecycle_db = tmp_path / "lifecycle.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(tmp_path / "consent.db"))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(lifecycle_db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    MedxConsentService().create_grant(
        patient_ref="synthetic-demo",
        issuer_patient_actor_id="patient-issuer",
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["care_coordination"],
        purposes=["integrative_evidence"],
    )
    reset_integrative_store_for_tests(str(db))
    reset_integrative_knowledge_for_tests()
    reset_integrative_service_for_tests()
    reset_audit_chain_for_tests()
    knowledge_db = tmp_path / "integrative_knowledge.db"
    from src.medical.integrative.knowledge import service as ik_service_mod
    from src.medical.integrative.knowledge.loaders import load_all_fixture_slices
    from src.medical.integrative.knowledge.service import IntegrativeKnowledgeService

    ik_store = IntegrativeKnowledgeStore(db_path=knowledge_db)
    load_all_fixture_slices(ik_store)
    integrative_knowledge = IntegrativeKnowledgeService(store=ik_store)
    monkeypatch.setattr(ik_service_mod, "get_integrative_knowledge_service", lambda: integrative_knowledge)
    fake_knowledge = FakeKnowledgeSearch()
    svc = IntegrativeService(
        source_aggregator=IntegrativeSourceAggregator(fake_knowledge, integrative_knowledge),
    )
    from src.medical.integrative import service as service_mod

    monkeypatch.setattr(service_mod, "get_integrative_service", lambda: svc)
    yield svc
    reset_integrative_service_for_tests()
    reset_integrative_store_for_tests()
