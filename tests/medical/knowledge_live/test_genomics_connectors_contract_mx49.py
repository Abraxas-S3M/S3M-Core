"""MX-49 live contract checks (skipped unless S3M_MEDX_KNOWLEDGE_LIVE=1)."""

from __future__ import annotations

import os

import pytest

from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors


@pytest.mark.slow
def test_registered_genomics_sources_have_connectors() -> None:
    if os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") != "1":
        pytest.skip("live knowledge egress not acknowledged")
    platform = load_knowledge_config()
    expected = {
        "clinvar",
        "gnomad",
        "clingen",
        "civic",
        "ensembl_vep",
        "cpic",
        "open_targets",
        "gwas_catalog",
        "pgs_catalog",
    }
    missing = expected - set(platform.sources.keys())
    assert not missing, f"missing configured sources: {missing}"
    egress = KnowledgeEgressClient(platform.all_allowed_hosts)
    connectors = build_connectors(platform=platform, egress=egress)
    for sid in expected:
        assert sid in connectors
        health = connectors[sid].health()
        assert health["status"] == "ok"
