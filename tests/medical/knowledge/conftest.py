"""Knowledge connector test fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport


@pytest.fixture()
def knowledge_service(tmp_path: Path) -> KnowledgeService:
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    cache = KnowledgeCache(tmp_path / "knowledge_cache.db")
    connectors = build_connectors(platform=platform, egress=egress)
    return KnowledgeService(platform=platform, cache=cache, connectors=connectors)
