"""MX-18 — knowledge refresh port fails closed until MX-05 is merged."""

from __future__ import annotations

import pytest

from src.medical.genomics.knowledge_refresh import (
    KnowledgeRefreshUnavailableError,
    StubKnowledgeRefreshPort,
    get_knowledge_refresh_port,
)
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport


@pytest.fixture()
def fixture_knowledge_service() -> KnowledgeService:
    platform = load_knowledge_config()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=FixtureKnowledgeTransport())
    connectors = build_connectors(platform=platform, egress=egress)
    return KnowledgeService(platform=platform, connectors=connectors)


def test_stub_knowledge_refresh_fails_closed() -> None:
    port = StubKnowledgeRefreshPort()
    with pytest.raises(KnowledgeRefreshUnavailableError):
        port.pull_clinvar_or_clingen_release(source_id="clinvar")


def test_get_knowledge_refresh_port_returns_genomics_port(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.medical.genomics.knowledge_refresh import GenomicsKnowledgeRefreshPort

    port = get_knowledge_refresh_port()
    assert isinstance(port, GenomicsKnowledgeRefreshPort)
    monkeypatch.setattr(port, "_service", fixture_knowledge_service)
    release = port.pull_clinvar_or_clingen_release(source_id="clingen")
    assert release.assertions
