"""MX-50 — tiered integrative knowledge base (synthetic fixtures only)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.integrative.knowledge.config import load_integrative_knowledge_config
from src.medical.integrative.knowledge.loaders import load_all_fixture_slices
from src.medical.integrative.knowledge.models import SourceTier, TRADITIONAL_USE_LABEL
from src.medical.integrative.knowledge.natural_medicines import NaturalMedicinesAdapter
from src.medical.integrative.knowledge.store import IntegrativeKnowledgeStore
from src.medical.integrative.phytochemical_enrichment import PhytochemicalMechanismEnrichment
from src.medical.integrative.sources import FakeKnowledgeSearch, IntegrativeSourceAggregator
from src.medical.precision.interaction_graph import Finding, InteractionReport
from src.medical.precision.treatment_route_score import RouteInput, score_route
from src.medical.precision.evidence_certainty import Certainty


@pytest.fixture()
def ik_store(tmp_path: Path) -> IntegrativeKnowledgeStore:
    store = IntegrativeKnowledgeStore(db_path=tmp_path / "ik.db")
    load_all_fixture_slices(store)
    return store


def test_fixture_slices_carry_tiers_and_provenance(ik_store: IntegrativeKnowledgeStore) -> None:
    facts = ik_store.search("turmeric")
    assert facts
    tiers = {f.tier for f in facts}
    assert SourceTier.T5 in tiers
    assert SourceTier.T1 in tiers
    for fact in facts:
        assert fact.provenance.source_id
        assert fact.provenance.licence
        assert fact.provenance.content_sha256


def test_licence_gate_blocks_imppat_and_natural_medicines() -> None:
    cfg = load_integrative_knowledge_config()
    assert not cfg.is_operable("imppat")
    assert not cfg.is_operable("natural_medicines")
    nm = NaturalMedicinesAdapter(cfg)
    assert not nm.is_enabled()
    assert nm.search("turmeric") == []


def test_aggregator_surfaces_tiered_integrative_refs(ik_store: IntegrativeKnowledgeStore) -> None:
    from src.medical.integrative.knowledge.service import IntegrativeKnowledgeService

    svc = IntegrativeKnowledgeService(store=ik_store)
    agg = IntegrativeSourceAggregator(FakeKnowledgeSearch(), svc)
    bundle = agg.gather(name="turmeric", ingredients=["curcumin"])
    assert bundle.integrative_knowledge_refs.get("duke_phytochemical")
    assert bundle.knowledge_tiers
    assert bundle.ema_regulatory_status == "traditional_use"
    assert bundle.dhara_link_out is not None
    assert "imppat" not in bundle.integrative_knowledge_refs
    assert "natural_medicines" not in bundle.integrative_knowledge_refs


def test_traditional_use_facts_labelled(ik_store: IntegrativeKnowledgeStore) -> None:
    from src.medical.integrative.knowledge.service import IntegrativeKnowledgeService

    svc = IntegrativeKnowledgeService(store=ik_store)
    trad = svc.traditional_use_facts("turmeric")
    assert trad
    assert all(f.tier == SourceTier.T5 for f in trad)
    assert TRADITIONAL_USE_LABEL.split("—")[0].strip() in trad[0].body or "traditional" in trad[0].body.lower()


def test_t5_traditional_only_route_score_ceiling() -> None:
    route = RouteInput(
        route_id="ayur-turmeric",
        label="Turmeric (traditional documentation only)",
        domain="ayurvedic",
        role="adjunct",
        certainty=Certainty.HIGH,
        traditional_use_only=True,
        personal_fit=1.0,
        expected_benefit=1.0,
        feasibility=1.0,
        data_completeness=1.0,
        evidence_consistency=1.0,
    )
    scored = score_route(route)
    assert scored.score is not None
    assert scored.score <= 25
    assert scored.ceiling == 25


def test_phytochemical_enrichment_is_info_only_never_gates(
    ik_store: IntegrativeKnowledgeStore,
) -> None:
    from src.medical.integrative.knowledge.service import IntegrativeKnowledgeService

    svc = IntegrativeKnowledgeService(store=ik_store)
    enricher = PhytochemicalMechanismEnrichment(svc)
    findings = enricher.enrich(("st johns wort",))
    assert findings
    assert all(f.severity == "info" for f in findings)
    rep = InteractionReport(findings=[Finding(f.severity, f.mechanism, f.items, f.message) for f in findings])
    assert rep.max_severity == "info"


def test_knowledge_config_documents_operable_sources() -> None:
    cfg = load_integrative_knowledge_config()
    assert cfg.is_operable("duke_phytochemical")
    assert cfg.is_operable("ema_hmpc")
    dhara = cfg.sources["dhara"]
    assert dhara.link_out_only is True
