"""MX-35 — R2 interaction knowledge loader from DailyMed/RxNorm/openFDA."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from fixtures.medical.interactions.r2_knowledge_fixture import (
    R2_KNOWLEDGE,
    build_r2_knowledge_from_service,
    resolve_r2_knowledge,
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


def test_resolve_defaults_to_checked_in_fixture() -> None:
    reset_module_backends_cache()
    assert resolve_r2_knowledge() == R2_KNOWLEDGE


def test_build_from_service_includes_provenance(
    fixture_knowledge_service: KnowledgeService,
) -> None:
    built = build_r2_knowledge_from_service(fixture_knowledge_service, ("aspirin",))
    assert built
    row = next(iter(built.values()))
    prov = row.get("knowledge_provenance") or {}
    assert prov.get("source_id") in {"rxnorm", "dailymed", "openfda"}
    assert prov.get("record_id")
    assert prov.get("licence")
    assert prov.get("content_sha256")


def test_live_resolve_merges_without_dropping_fixture(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_module_backends_cache()
    monkeypatch.setenv("S3M_MEDX_KNOWLEDGE_LIVE", "1")
    doc = __import__("yaml").safe_load(
        Path("configs/medical/medx_knowledge_sources.yaml").read_text(encoding="utf-8")
    )
    doc["module_backends"]["interactions"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        "src.medical.knowledge.module_backend._load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    merged = resolve_r2_knowledge(fixture_knowledge_service, terms=("aspirin",))
    assert "simvastatin" in merged
    assert merged["simvastatin"] == R2_KNOWLEDGE["simvastatin"]


def test_live_without_egress_keeps_fixture(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    fixture_knowledge_service: KnowledgeService,
) -> None:
    reset_module_backends_cache()
    monkeypatch.delenv("S3M_MEDX_KNOWLEDGE_LIVE", raising=False)
    doc = __import__("yaml").safe_load(
        Path("configs/medical/medx_knowledge_sources.yaml").read_text(encoding="utf-8")
    )
    doc["module_backends"]["interactions"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        "src.medical.knowledge.module_backend._load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    with caplog.at_level(logging.WARNING):
        got = resolve_r2_knowledge(fixture_knowledge_service)
    assert got == R2_KNOWLEDGE
    assert any("S3M_MEDX_KNOWLEDGE_LIVE" in r.message for r in caplog.records)
