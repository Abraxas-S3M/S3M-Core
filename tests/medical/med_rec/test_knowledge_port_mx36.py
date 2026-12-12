"""MX-36 — med_rec knowledge port defaults to recorded fixtures (no network)."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from src.medical.knowledge.module_backend import reset_module_backends_cache
from src.medical.med_rec.knowledge_port import (
    DefaultMedRecKnowledgePort,
    FixtureMedRecKnowledgePort,
    get_med_rec_knowledge_port,
    reset_med_rec_knowledge_port_cache,
)


def test_get_med_rec_knowledge_port_defaults_fixture() -> None:
    reset_module_backends_cache()
    reset_med_rec_knowledge_port_cache()
    port = get_med_rec_knowledge_port()
    assert isinstance(port, FixtureMedRecKnowledgePort)
    match = port.normalize_drug_name("Metformin 500 MG Oral Tablet")
    assert match is not None
    assert match.rxcui == "860975"


def test_fixture_supplement_ingredients() -> None:
    port = FixtureMedRecKnowledgePort()
    rows = port.supplement_ingredients("dsld-syn-1001")
    assert rows[0]["name"] == "Cholecalciferol"


def test_live_requested_without_egress_stays_fixture(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import yaml

    from src.medical.knowledge import module_backend as mb

    reset_module_backends_cache()
    reset_med_rec_knowledge_port_cache()
    monkeypatch.delenv("S3M_MEDX_KNOWLEDGE_LIVE", raising=False)
    cfg = yaml.safe_load(
        Path("configs/medical/medx_knowledge_sources.yaml").read_text(encoding="utf-8")
    )
    doc = dict(cfg)
    doc["module_backends"]["med_rec"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        mb,
        "_load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    with caplog.at_level(logging.WARNING):
        port = get_med_rec_knowledge_port()
    assert isinstance(port, FixtureMedRecKnowledgePort)
    assert any("S3M_MEDX_KNOWLEDGE_LIVE" in rec.message for rec in caplog.records)


def test_live_backend_selects_default_port_when_egress_permitted(monkeypatch: pytest.MonkeyPatch) -> None:
    import yaml

    from src.medical.knowledge import module_backend as mb

    reset_module_backends_cache()
    reset_med_rec_knowledge_port_cache()
    monkeypatch.setenv("S3M_MEDX_KNOWLEDGE_LIVE", "1")
    cfg = yaml.safe_load(
        Path("configs/medical/medx_knowledge_sources.yaml").read_text(encoding="utf-8")
    )
    doc = dict(cfg)
    doc["module_backends"]["med_rec"]["knowledge_backend"] = "live"
    monkeypatch.setattr(
        mb,
        "_load_backends_doc",
        lambda _p: doc.get("module_backends") or {},
    )
    reset_module_backends_cache()
    port = get_med_rec_knowledge_port()
    assert isinstance(port, DefaultMedRecKnowledgePort)
