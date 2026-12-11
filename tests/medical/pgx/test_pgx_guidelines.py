"""CPIC / ClinPGx guideline lookup includes version and citation."""

from __future__ import annotations

from urllib.parse import urlparse

from src.medical.pgx.guidelines import lookup_recommendation
from src.medical.knowledge.service import KnowledgeService


def test_clopidogrel_guideline_includes_version_and_citation(knowledge_service: KnowledgeService) -> None:
    rec = lookup_recommendation(
        "CYP2C19",
        "intermediate_metabolizer",
        "clopidogrel",
        knowledge=knowledge_service,
    )
    assert rec is not None
    assert rec.guideline_version.startswith("CPIC-2013")
    assert urlparse(rec.citation).netloc == "cpicpgx.org"
    assert rec.licence_attribution
    assert rec.draft_notice.startswith("DRAFT")
