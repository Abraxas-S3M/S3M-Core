"""PGx tests — isolated store, fixture knowledge transport, synthetic genomics consent."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from src.medical.pgx.service import PgxService
from src.medical.pgx.store import PgxStore
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport

PATIENT_REF = "synthetic-pgx-001"
CLINICIAN = "care-team-radiologist"


@pytest.fixture()
def pgx_store(tmp_path: Path) -> PgxStore:
    return PgxStore(db_path=str(tmp_path / "pgx.db"))


@pytest.fixture()
def knowledge_service(tmp_path: Path) -> KnowledgeService:
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    cache = KnowledgeCache(tmp_path / "knowledge_cache.db")
    connectors = build_connectors(platform=platform, egress=egress)
    return KnowledgeService(platform=platform, cache=cache, connectors=connectors)


@pytest.fixture()
def pgx_service(pgx_store: PgxStore, knowledge_service: KnowledgeService, monkeypatch: pytest.MonkeyPatch) -> PgxService:
    monkeypatch.setattr("src.medical.pgx.guidelines.get_knowledge_service", lambda: knowledge_service)
    return PgxService(store=pgx_store)


@pytest.fixture(autouse=True)
def _medx_pgx_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_PGX_USE_RECORDED", "1")
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(tmp_path / "consent_hooks.db"))
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    svc = MedxConsentService()
    for patient in (PATIENT_REF, "synthetic"):
        svc.create_grant(
            patient_ref=patient,
            issuer_patient_actor_id=f"{patient}-issuer",
            grantee_type="person",
            grantee_ref=CLINICIAN,
            categories=["genomics"],
            purposes=["treatment"],
        )
