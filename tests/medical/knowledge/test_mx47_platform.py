"""MX-47 — plug-in sources, tiers, licence gate, PMC efetch, openFDA."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from src.medical.knowledge.config import KnowledgeSourceConfig, load_knowledge_config
from src.medical.knowledge.licence_gate import KnowledgeLicenceError, assert_retrieval_permitted
from src.medical.knowledge.plugins import get_connector_class, registered_connector_ids
from src.medical.knowledge.service import KnowledgeService
from src.medical.precision.interaction_service import InteractionScreeningService


def test_all_configured_sources_have_plugins() -> None:
    cfg = load_knowledge_config()
    registered = registered_connector_ids()
    for sid, scfg in cfg.sources.items():
        if scfg.managed_by and scfg.managed_by != "knowledge":
            continue  # built by its owning subsystem (terminology, integrative)
        assert sid in registered
        get_connector_class(sid)


def test_managed_sources_are_listed_but_not_built() -> None:
    from src.medical.knowledge.registry import build_connectors

    cfg = load_knowledge_config()
    managed = {sid for sid, scfg in cfg.sources.items() if scfg.managed_by}
    assert {"mesh", "icd11", "hpo_terms", "duke_phytochemical", "ema_hmpc"} <= managed
    built = build_connectors(platform=cfg)
    assert not managed & set(built)


def test_real_egress_refused_when_live_disabled(monkeypatch) -> None:
    import pytest

    from src.medical.knowledge.egress import KnowledgeEgressClient, KnowledgeEgressDeniedError

    monkeypatch.delenv("S3M_MEDX_KNOWLEDGE_LIVE", raising=False)
    client = KnowledgeEgressClient(frozenset({"civicdb.org"}))
    with pytest.raises(KnowledgeEgressDeniedError):
        client.get_json("https://civicdb.org/api/graphql")


def test_fragment_duplicate_source_id_raises(tmp_path: Path) -> None:
    root = tmp_path / "configs" / "medical"
    root.mkdir(parents=True)
    frag_dir = root / "knowledge_sources.d"
    frag_dir.mkdir()
    main = root / "medx_knowledge_sources.yaml"
    main.write_text(
        textwrap.dedent(
            """
            defaults:
              cache_ttl_seconds: 60
            sources:
              demo_a:
                display_name: A
                tier: T3
                commercial_use: true
                licence_cleared: true
                licence: test
                allowed_hosts: [example.com]
                base_url: https://example.com/
                record_id_kind: id
            """
        ).strip(),
        encoding="utf-8",
    )
    (frag_dir / "dup.yaml").write_text(
        "sources:\n  demo_a:\n    display_name: dup\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate knowledge source"):
        load_knowledge_config(main)


def test_licence_gate_blocks_non_cleared_non_commercial() -> None:
    cfg = KnowledgeSourceConfig(
        source_id="blocked",
        display_name="blocked",
        allowed_hosts=frozenset({"example.com"}),
        base_url="https://example.com/",
        licence="non_commercial_research_only",
        cache_ttl_seconds=60,
        rate_limit_per_second=1.0,
        rate_limit_per_second_with_api_key=None,
        record_id_kind="id",
        commercial_use="non_commercial",
        licence_cleared=False,
        enabled=True,
    )
    with pytest.raises(KnowledgeLicenceError):
        assert_retrieval_permitted(cfg, commercial=True)


def test_list_sources_exposes_tier_and_licence(knowledge_service: KnowledgeService) -> None:
    rows = {r["source_id"]: r for r in knowledge_service.list_sources()}
    assert rows["openfda"]["tier"] == "T1"
    assert rows["pubmed"]["tier"] == "T3"
    assert "licence" in rows["dailymed"]


def test_pmc_efetch_fixture(knowledge_service: KnowledgeService) -> None:
    out = knowledge_service.search("pmc_oa", "PMC1234567")
    assert out["results"][0]["record_id"] == "PMC1234567"
    assert "Synthetic PMC" in out["results"][0]["title"]


def test_openfda_endpoints(knowledge_service: KnowledgeService) -> None:
    label = knowledge_service.search("openfda", "Synthetic")
    assert label["results"][0]["payload"].get("openfda_endpoint") == "label"
    enforcement = knowledge_service.search("openfda", "endpoint:drug/enforcement Synthetic")
    assert enforcement["results"][0]["payload"].get("openfda_endpoint") == "drug/enforcement"
    events = knowledge_service.search("openfda", "drug/event:Synthetic Drug")
    assert events["results"][0]["payload"].get("faers_signal_notice")


def test_openfda_label_enrichment_wiring() -> None:
    svc = InteractionScreeningService()
    report = svc.screen(["synthetic drug"], phenotypes={})
    mechanisms = {f.mechanism for f in report.findings}
    assert "enrichment:openfda:drug_interactions" in mechanisms
