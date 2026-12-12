"""Citation enforcement, abstention, and extractive path (MX-51)."""

from __future__ import annotations

from src.medical.grounding.answer import GroundedAnswerService
from src.medical.grounding.models import EvidenceItem, EvidencePack
from src.medical.literature.citations import filter_sentences_by_citations


def test_filter_removes_uncited_claim() -> None:
    allowed = {"PMID:38123456"}
    filtered, cites = filter_sentences_by_citations(
        "Unsupported claim (PMID:99999999). Supported (PMID:38123456).",
        allowed,
    )
    assert "99999999" not in filtered
    assert cites == ["PMID:38123456"]


def test_abstain_on_empty_pack() -> None:
    pack = EvidencePack(question="empty", items=[])
    result = GroundedAnswerService().answer("empty", pack)
    assert result.abstained
    assert result.abstain_reason == "insufficient_evidence_empty_pack"


def test_extractive_emits_cited_claims() -> None:
    pack = EvidencePack(
        question="statin",
        items=[
            EvidenceItem(
                ref="pubmed:38123456",
                citation_ref="PMID:38123456",
                source_id="pubmed",
                record_id="38123456",
                snippet="Randomized statin trial in SLCO1B1 carriers.",
                tier=3,
                certainty="moderate",
            )
        ],
    )
    result = GroundedAnswerService().answer("statin", pack)
    assert not result.abstained
    assert result.claims
    assert all(c.citations for c in result.claims)
    assert result.extraction_method == "extractive"
