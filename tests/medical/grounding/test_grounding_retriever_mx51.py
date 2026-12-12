"""Evidence retriever fan-out, ranking, and fixture knowledge (MX-51)."""

from __future__ import annotations

from src.medical.grounding.models import GroundingContext
from src.medical.grounding.retriever import EvidenceRetriever


def test_retriever_returns_ranked_pack() -> None:
    retriever = EvidenceRetriever()
    pack = retriever.retrieve(
        "SLCO1B1 statin safety",
        GroundingContext(genotype=["SLCO1B1"], medications=["statin"]),
        ["literature", "trials", "drugs"],
    )
    assert pack.items
    refs = {item.ref for item in pack.items}
    assert len(refs) == len(pack.items)
    tiers = [item.tier for item in pack.items]
    assert tiers == sorted(tiers)


def test_pubmed_fixture_ref_shape() -> None:
    retriever = EvidenceRetriever()
    pack = retriever.retrieve("metformin", domains=["literature"])
    pubmed_items = [i for i in pack.items if i.source_id == "pubmed"]
    assert pubmed_items
    assert pubmed_items[0].ref.startswith("pubmed:")
    assert pubmed_items[0].citation_ref.startswith("PMID:")
