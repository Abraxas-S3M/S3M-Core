"""Shared recorded-knowledge patch for MEDX tests (no outbound HTTP)."""

from __future__ import annotations

from pathlib import Path

import pytest


def install_fixture_knowledge_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.medical.grounding.service import reset_grounding_service_for_tests
    from src.medical.knowledge.cache import KnowledgeCache
    from src.medical.knowledge.config import load_knowledge_config
    from src.medical.knowledge.egress import KnowledgeEgressClient
    from src.medical.knowledge.registry import build_connectors
    from src.medical.knowledge.service import KnowledgeService, reset_knowledge_service_for_tests
    from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport

    reset_knowledge_service_for_tests()
    reset_grounding_service_for_tests()
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    cache = KnowledgeCache(tmp_path / "medx_knowledge_autouse.db")
    svc = KnowledgeService(
        platform=platform,
        cache=cache,
        connectors=build_connectors(platform=platform, egress=egress),
    )

    def _get() -> KnowledgeService:
        return svc

    monkeypatch.setattr("src.medical.knowledge.service.get_knowledge_service", _get)
    monkeypatch.setattr("src.medical.knowledge.get_knowledge_service", _get)


@pytest.fixture(autouse=True)
def _medx_fixture_knowledge_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    install_fixture_knowledge_service(tmp_path, monkeypatch)
    yield
    from src.medical.grounding.service import reset_grounding_service_for_tests
    from src.medical.knowledge.service import reset_knowledge_service_for_tests

    reset_knowledge_service_for_tests()
    reset_grounding_service_for_tests()