"""CPIC / ClinPGx guideline lookup via MX-05 knowledge connector (rate-limited)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from src.medical.knowledge.service import KnowledgeService, get_knowledge_service
from src.medical.pgx.models import PgxRecommendation


def _normalize_phenotype(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def _guidelines_from_payload(payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    rows = payload.get("cpicGuidelines") or payload.get("guidelines") or []
    return [r for r in rows if isinstance(r, dict)]


def lookup_recommendation(
    gene: str,
    phenotype: str,
    drug: str,
    *,
    knowledge: Optional[KnowledgeService] = None,
) -> Optional[PgxRecommendation]:
    """
    Map (gene, phenotype, drug) to CPIC-style text using ClinPGx knowledge records.

    Respects knowledge rate limits (<=2 req/s for clinpgx) and returns licence attribution.
    """
    svc = knowledge or get_knowledge_service()
    gene_key = gene.strip().upper()
    drug_key = drug.strip().lower()
    pheno_key = _normalize_phenotype(phenotype)

    search = svc.search("clinpgx", gene_key)
    results = search.get("results") or []
    licence = str(search.get("licence") or "")
    source_version = str(search.get("source_version") or "clinpgx")
    attribution = ""
    guidelines: List[Dict[str, Any]] = []
    for row in results:
        if not isinstance(row, dict):
            continue
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else row
        attribution = str(payload.get("attribution") or attribution)
        guidelines.extend(_guidelines_from_payload(payload))

    for guide in guidelines:
        guide_drug = str(guide.get("drug") or "").strip().lower()
        if guide_drug != drug_key:
            continue
        applies = guide.get("appliesToPhenotypes") or guide.get("phenotypes") or []
        normalized_applies = {_normalize_phenotype(str(p)) for p in applies}
        if pheno_key not in normalized_applies:
            continue
        return PgxRecommendation(
            gene=gene_key,
            phenotype=pheno_key,
            drug=drug_key,
            recommendation_text=str(guide.get("recommendationText") or guide.get("text") or ""),
            strength=str(guide.get("strength") or "unspecified"),
            guideline_version=str(guide.get("guidelineVersion") or guide.get("version") or ""),
            citation=str(guide.get("citation") or search.get("url") or ""),
            licence_attribution=attribution or f"ClinPGx / CPIC ({licence})",
            knowledge_source_version=source_version,
        )
    return None
