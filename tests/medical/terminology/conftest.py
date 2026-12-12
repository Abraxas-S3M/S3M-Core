"""Terminology service fixtures."""

from __future__ import annotations

import httpx
import pytest

from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from src.medical.terminology.cache import TerminologyCache
from src.medical.terminology.registry import build_terminology_connectors
from src.medical.terminology.rxnorm_bridge import RxNormBridge
from src.medical.terminology.service import TerminologyService
from src.medical.terminology.source_config import all_allowed_hosts, load_terminology_source_fragments
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport
from tests.medical.terminology.fixture_transport import TerminologyFixtureTransport


@pytest.fixture(autouse=True)
def _medx_api_flags(monkeypatch) -> None:
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")


class _MergedTransport(httpx.BaseTransport):
    def __init__(self) -> None:
        self._knowledge = FixtureKnowledgeTransport()
        self._terminology = TerminologyFixtureTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = (request.url.host or "").lower()
        if host == "rxnav.nlm.nih.gov":
            return self._knowledge.handle_request(request)
        response = self._terminology.handle_request(request)
        if response.status_code >= 400:
            return self._knowledge.handle_request(request)
        return response


@pytest.fixture()
def terminology_service(tmp_path) -> TerminologyService:
    fragments = load_terminology_source_fragments()
    hosts = all_allowed_hosts(fragments)
    platform = load_knowledge_config()
    hosts = frozenset(set(hosts) | set(platform.all_allowed_hosts))
    transport = _MergedTransport()
    egress = KnowledgeEgressClient(hosts, transport=transport)
    connectors = build_terminology_connectors(fragments=fragments, egress=egress)
    knowledge = KnowledgeService(
        platform=platform,
        cache=KnowledgeCache(tmp_path / "knowledge.db"),
        connectors=build_connectors(platform=platform, egress=egress),
    )
    return TerminologyService(
        connectors=connectors,
        cache=TerminologyCache(),
        rxnorm=RxNormBridge(knowledge),
    )
