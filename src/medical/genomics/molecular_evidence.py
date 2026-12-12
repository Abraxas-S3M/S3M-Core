"""Open molecular evidence for tumor-board review (CIViC via knowledge layer)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.knowledge.service import KnowledgeService, get_knowledge_service


def civic_evidence_for_gene_variant(
    *,
    gene_symbol: str,
    variant_label: str,
    genome_build: str = "GRCh38",
    knowledge: Optional[KnowledgeService] = None,
) -> Dict[str, Any]:
    """
    Fetch CIViC evidence summaries for board packets — never implies therapy selection.

    Queries are build-scoped; variant labels are synthetic engineering tokens only.
    """
    svc = knowledge or get_knowledge_service()
    gene = gene_symbol.strip().upper()
    variant = variant_label.strip()
    query = f"build:{genome_build}|{gene} {variant}"
    out = svc.search("civic", query)
    rows: List[Dict[str, Any]] = list(out.get("results") or [])
    return {
        "draft_notice": "DRAFT — clinician review required",
        "source_id": "civic",
        "genome_build": genome_build,
        "query": query,
        "licence": out.get("licence"),
        "evidence": rows,
        "research_context_only": False,
    }
