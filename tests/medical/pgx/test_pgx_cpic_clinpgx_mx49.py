"""MX-49 CPIC and ClinPGx side-by-side PGx guideline display."""

from __future__ import annotations

from src.medical.pgx.guidelines import lookup_dual_guidelines, lookup_recommendation
from src.medical.knowledge.service import KnowledgeService


def test_agreement_view_lists_both_sources(knowledge_service: KnowledgeService) -> None:
    dual = lookup_dual_guidelines(
        "CYP2C19",
        "intermediate_metabolizer",
        "clopidogrel",
        knowledge=knowledge_service,
    )
    assert dual.clinpgx is not None
    assert dual.cpic is not None
    assert dual.agreement is True


def test_lookup_recommendation_reports_versions(knowledge_service: KnowledgeService) -> None:
    rec = lookup_recommendation(
        "CYP2C19",
        "intermediate_metabolizer",
        "clopidogrel",
        knowledge=knowledge_service,
    )
    assert rec is not None
    assert "clinpgx=" in rec.knowledge_source_version
    assert "cpic=" in rec.knowledge_source_version
    assert rec.cpic_guideline_version
