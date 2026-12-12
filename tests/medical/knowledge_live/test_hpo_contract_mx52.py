"""Live contract test for disease_knowledge connectors (fixture transport, no network)."""

from __future__ import annotations

from src.medical.disease_knowledge.connectors.registry import import_connectors, registered_connectors
from src.medical.disease_knowledge.knowledge_config import enabled_hosts, load_source_fragments


def test_hpo_connector_provenance_fields() -> None:
    import_connectors()
    from src.medical.disease_knowledge.connectors.hpo import HpoKnowledgeConnector
    from src.medical.knowledge.egress import KnowledgeEgressClient

    sources = load_source_fragments()
    cfg = sources["hpo"]
    egress = KnowledgeEgressClient(enabled_hosts(sources))
    conn = HpoKnowledgeConnector(egress=egress, source_cfg=cfg)
    recs = conn.fetch("record_id:HP:0001166")
    assert recs
    rec = recs[0]
    assert rec.source_id == "hpo"
    assert rec.licence
    assert rec.content_sha256
    assert rec.url.startswith("https://")
    assert "hpo" in registered_connectors()
