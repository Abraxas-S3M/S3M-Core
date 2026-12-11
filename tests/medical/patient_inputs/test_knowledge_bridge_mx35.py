"""MX-35 — patient_inputs knowledge seam on MX-05 connectors."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.module_backend import reset_module_backends_cache
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from src.medical.patient_inputs.knowledge_bridge import (
    BarcodeLookupResult,
    LiveKnowledgeConnector,
    SyntheticKnowledgeConnector,
    get_knowledge_connector,
    reset_knowledge_connector_cache,
)
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport


@pytest.fixture()
def fixture_knowledge_service(tmp_path: Path) -> KnowledgeService:
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    cache = KnowledgeCache(tmp_path / "mx35_patient_cache.db")
    connectors = build_connectors(platform=platform, egress=egress)
    return KnowledgeService(platform=platform, cache=cache, connectors=connectors)


def test_default_connector_is_synthetic_fixture() -> None:
    reset_knowledge_connector_cache()
    conn = get_knowledge_connector()
    assert isinstance(conn, SyntheticKnowledgeConnector)


def test_live_recorded_usda_matches_fixture_shape(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_module_backends_cache()
    monkeypatch.setenv("S3M_MEDX_KNOWLEDGE_LIVE", "1")
    cfg_path = Path("configs/medical/medx_knowledge_sources.yaml")
    raw = cfg_path.read_text(encoding="utf-8")
    if "patient_inputs:" in raw and "knowledge_backend: fixture" in raw:
        monkeypatch.chdir(Path.cwd())
    # Force live backend for this test only.
    doc = __import__("yaml").safe_load(raw)
    doc["module_backends"]["patient_inputs"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        "src.medical.knowledge.module_backend._load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    reset_knowledge_connector_cache()
    live = LiveKnowledgeConnector()
    monkeypatch.setattr(live, "_service", fixture_knowledge_service)
    got = live.lookup_food_barcode("apple")
    assert got is not None
    assert got.provider == "usda_fdc"
    assert got.description
    assert got.source_id == "usda_fdc"
    assert got.record_id
    assert got.url
    assert got.licence
    assert got.content_sha256
    assert isinstance(got, BarcodeLookupResult)


def test_live_without_egress_ack_falls_back_to_fixture(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    reset_module_backends_cache()
    monkeypatch.delenv("S3M_MEDX_KNOWLEDGE_LIVE", raising=False)
    doc = __import__("yaml").safe_load(
        Path("configs/medical/medx_knowledge_sources.yaml").read_text(encoding="utf-8")
    )
    doc["module_backends"]["patient_inputs"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        "src.medical.knowledge.module_backend._load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    reset_knowledge_connector_cache()
    with caplog.at_level(logging.WARNING):
        conn = get_knowledge_connector()
    assert isinstance(conn, SyntheticKnowledgeConnector)
    assert any("S3M_MEDX_KNOWLEDGE_LIVE" in r.message for r in caplog.records)


def test_open_food_facts_never_written_to_knowledge_cache(
    fixture_knowledge_service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str]] = []

    def tracking_put(self, rec, *, ttl_seconds: int = 0) -> None:  # noqa: ANN001
        calls.append((rec.source_id, rec.record_id))

    monkeypatch.setattr(KnowledgeCache, "put", tracking_put)
    connector = LiveKnowledgeConnector()
    monkeypatch.setattr(connector, "_service", fixture_knowledge_service)
    monkeypatch.setattr(
        "src.medical.patient_inputs.knowledge_bridge.knowledge_live_egress_permitted",
        lambda: False,
    )
    payload = connector.lookup_open_food_facts_live("3017620422003")
    assert payload is not None
    assert not any(sid == "open_food_facts" for sid, _ in calls)
