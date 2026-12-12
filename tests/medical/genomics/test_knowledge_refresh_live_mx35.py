"""MX-35 — genomics ClinPGx refresh via KnowledgeService."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from src.medical.genomics.knowledge_refresh import (
    KnowledgeRefreshUnavailableError,
    LiveClinPgxKnowledgeRefreshPort,
    get_knowledge_refresh_port,
)
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.module_backend import reset_module_backends_cache
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport


@pytest.fixture()
def fixture_knowledge_service() -> KnowledgeService:
    platform = load_knowledge_config()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=FixtureKnowledgeTransport())
    connectors = build_connectors(platform=platform, egress=egress)
    return KnowledgeService(platform=platform, connectors=connectors)


def test_clinvar_available_with_fixture_service(fixture_knowledge_service: KnowledgeService) -> None:
    port = LiveClinPgxKnowledgeRefreshPort()
    port._service = fixture_knowledge_service  # type: ignore[attr-defined]
    release = port.pull_clinvar_or_clingen_release(source_id="clinvar")
    assert release.source.source_id == "clinvar"
    assert release.assertions


def test_clinpgx_live_pull_has_provenance(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    port = LiveClinPgxKnowledgeRefreshPort()
    monkeypatch.setattr(port, "_service", fixture_knowledge_service)
    release = port.pull_clinvar_or_clingen_release(source_id="clinpgx")
    assert release.assertions
    assert release.source.source_id == "clinpgx"
    assert release.source.content_digest_sha256
    assert "CC BY-SA" in release.synthetic_label or "ClinPGx" in release.synthetic_label


def test_default_port_serves_clingen_with_fixtures(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_module_backends_cache()
    port = get_knowledge_refresh_port()
    monkeypatch.setattr(port, "_service", fixture_knowledge_service)
    release = port.pull_clinvar_or_clingen_release(source_id="clingen")
    assert release.source.source_id == "clingen"


def test_live_get_port_when_configured(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_module_backends_cache()
    monkeypatch.setenv("S3M_MEDX_KNOWLEDGE_LIVE", "1")
    doc = __import__("yaml").safe_load(
        Path("configs/medical/medx_knowledge_sources.yaml").read_text(encoding="utf-8")
    )
    doc["module_backends"]["genomics"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        "src.medical.knowledge.module_backend._load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    with caplog.at_level(logging.WARNING):
        port = get_knowledge_refresh_port()
    assert isinstance(port, LiveClinPgxKnowledgeRefreshPort)
    monkeypatch.setattr(port, "_service", fixture_knowledge_service)
    release = port.pull_clinvar_or_clingen_release(source_id="clinpgx")
    assert release.assertions
