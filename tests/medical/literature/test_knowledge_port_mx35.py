"""MX-35 — literature knowledge port wired to KnowledgeService."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.module_backend import reset_module_backends_cache
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from src.medical.literature.knowledge_port import (
    FixtureKnowledgeConnector,
    LiveLiteratureKnowledgeConnector,
    resolve_knowledge_connector,
)
from src.medical.literature.models import PersonalHealthSignature
from src.medical.literature.retrieve import retrieve_literature
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport


@pytest.fixture()
def fixture_knowledge_service(tmp_path: Path) -> KnowledgeService:
    platform = load_knowledge_config()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=FixtureKnowledgeTransport())
    connectors = build_connectors(platform=platform, egress=egress)
    return KnowledgeService(platform=platform, connectors=connectors)


def test_resolve_defaults_to_fixture_connector() -> None:
    reset_module_backends_cache()
    assert isinstance(resolve_knowledge_connector(), FixtureKnowledgeConnector)


def test_live_connector_recorded_pubmed_has_provenance(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connector = LiveLiteratureKnowledgeConnector()
    monkeypatch.setattr(connector, "_service", fixture_knowledge_service)
    recs = connector.search_pubmed("diabetes synthetic", limit=5)
    assert recs
    row = recs[0]
    assert row.ref_id.startswith("PMID:")
    assert row.licence
    assert row.url
    assert row.content_sha256


def test_live_retrieval_shape_compatible_with_fixture_bundle(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = FixtureKnowledgeConnector("statin_slco1b1")
    live = LiveLiteratureKnowledgeConnector()
    monkeypatch.setattr(live, "_service", fixture_knowledge_service)

    phs = PersonalHealthSignature(
        medications=["statin"],
        genotype=["SLCO1B1"],
        outcome_focus="myopathy",
    )
    _, fixture_recs = retrieve_literature(phs, fixture)
    _, live_recs = retrieve_literature(phs, live)
    assert fixture_recs
    assert live_recs
    for rec in live_recs:
        assert rec.ref_id
        assert rec.source in {"pubmed", "clinicaltrials", "dailymed"}
        assert rec.licence or rec.url


def test_live_backend_without_egress_falls_back(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_module_backends_cache()
    monkeypatch.delenv("S3M_MEDX_KNOWLEDGE_LIVE", raising=False)
    doc = __import__("yaml").safe_load(
        Path("configs/medical/medx_knowledge_sources.yaml").read_text(encoding="utf-8")
    )
    doc["module_backends"]["literature"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        "src.medical.knowledge.module_backend._load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    with caplog.at_level(logging.WARNING):
        conn = resolve_knowledge_connector()
    assert isinstance(conn, FixtureKnowledgeConnector)
    assert any("S3M_MEDX_KNOWLEDGE_LIVE" in r.message for r in caplog.records)
