"""Egress allowlist enforcement."""

from __future__ import annotations

import pytest

from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient, KnowledgeEgressDeniedError
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport


def test_egress_denies_unlisted_host() -> None:
    platform = load_knowledge_config()
    client = KnowledgeEgressClient(platform.all_allowed_hosts, transport=FixtureKnowledgeTransport())
    with pytest.raises(KnowledgeEgressDeniedError):
        client.get_text("https://evil.example/not-allowed")
