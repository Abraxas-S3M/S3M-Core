"""Knowledge HTTP routes return licence and URL metadata."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge import service as knowledge_service_mod
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport

_FIXTURE_HEADERS = {
    "X-Medx-Fixture-Actor": "demo-clinician",
    "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    svc = knowledge_service_mod.KnowledgeService(
        platform=platform,
        cache=KnowledgeCache(tmp_path / "api_cache.db"),
        connectors=build_connectors(platform=platform, egress=egress),
    )
    monkeypatch.setattr(knowledge_service_mod, "_SERVICE", svc)
    return TestClient(app)


def test_knowledge_search_route(client: TestClient) -> None:
    response = client.get(
        "/api/medical/knowledge/search",
        params={"source": "pubmed", "q": "diabetes"},
        headers=_FIXTURE_HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "pubmed"
    assert body["licence"]
    assert body["url"]
    assert body["results"]


def test_knowledge_get_by_id_route(client: TestClient) -> None:
    client.get(
        "/api/medical/knowledge/search",
        params={"source": "rxnorm", "q": "aspirin"},
        headers=_FIXTURE_HEADERS,
    )
    response = client.get("/api/medical/knowledge/rxnorm/12345", headers=_FIXTURE_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["found"] is True
    assert body["record"]["record_id"] == "12345"
    assert body["licence"]
