"""CPIC / ClinPGx guideline lookup via MX-05 knowledge connector (rate-limited)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from src.medical.knowledge.service import KnowledgeService, get_knowledge_service
from src.medical.pgx.models import PgxDualGuidelineView, PgxGuidelineSourceView, PgxRecommendation


def _normalize_phenotype(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def _guidelines_from_payload(payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    rows = payload.get("cpicGuidelines") or payload.get("guidelines") or []
    return [r for r in rows if isinstance(r, dict)]


def _match_guideline(
    guidelines: List[Dict[str, Any]],
    *,
    drug_key: str,
    pheno_key: str,
) -> Optional[Dict[str, Any]]:
    for guide in guidelines:
        guide_drug = str(guide.get("drug") or "").strip().lower()
        if guide_drug != drug_key:
            continue
        applies = guide.get("appliesToPhenotypes") or guide.get("phenotypes") or []
        normalized_applies = {_normalize_phenotype(str(p)) for p in applies}
        if pheno_key not in normalized_applies:
            continue
        return guide
    return None


def lookup_dual_guidelines(
    gene: str,
    phenotype: str,
    drug: str,
    *,
    knowledge: Optional[KnowledgeService] = None,
) -> PgxDualGuidelineView:
    """Return CPIC and ClinPGx matches side by side for clinician review."""
    svc = knowledge or get_knowledge_service()
    gene_key = gene.strip().upper()
    drug_key = drug.strip().lower()
    pheno_key = _normalize_phenotype(phenotype)

    clinpgx_view: Optional[PgxGuidelineSourceView] = None
    cpic_view: Optional[PgxGuidelineSourceView] = None

    clinpgx = svc.search("clinpgx", gene_key)
    clinpgx_guides: List[Dict[str, Any]] = []
    for row in clinpgx.get("results") or []:
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else row
        clinpgx_guides.extend(_guidelines_from_payload(payload))
    clinpgx_match = _match_guideline(clinpgx_guides, drug_key=drug_key, pheno_key=pheno_key)
    if clinpgx_match:
        clinpgx_view = PgxGuidelineSourceView(
            source_id="clinpgx",
            recommendation_text=str(clinpgx_match.get("recommendationText") or ""),
            strength=str(clinpgx_match.get("strength") or "unspecified"),
            guideline_version=str(clinpgx_match.get("guidelineVersion") or ""),
            citation=str(clinpgx_match.get("citation") or clinpgx.get("url") or ""),
            knowledge_source_version=str(clinpgx.get("source_version") or "clinpgx"),
            licence_attribution=str(clinpgx.get("licence") or ""),
        )

    cpic = svc.search("cpic", gene_key)
    cpic_guides: List[Dict[str, Any]] = []
    for row in cpic.get("results") or []:
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else row
        cpic_guides.extend(_guidelines_from_payload(payload))
    cpic_match = _match_guideline(cpic_guides, drug_key=drug_key, pheno_key=pheno_key)
    if cpic_match:
        cpic_view = PgxGuidelineSourceView(
            source_id="cpic",
            recommendation_text=str(cpic_match.get("recommendationText") or ""),
            strength=str(cpic_match.get("strength") or "unspecified"),
            guideline_version=str(cpic_match.get("guidelineVersion") or cpic_match.get("cpicVersion") or ""),
            citation=str(cpic_match.get("citation") or cpic.get("url") or ""),
            knowledge_source_version=str(cpic.get("source_version") or "cpic"),
            licence_attribution=str(cpic.get("licence") or ""),
        )

    agreement = False
    if clinpgx_view and cpic_view:
        agreement = (
            clinpgx_view.recommendation_text.strip().lower() == cpic_view.recommendation_text.strip().lower()
            or clinpgx_view.strength == cpic_view.strength
        )

    return PgxDualGuidelineView(
        gene=gene_key,
        phenotype=pheno_key,
        drug=drug_key,
        agreement=agreement,
        clinpgx=clinpgx_view,
        cpic=cpic_view,
    )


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

    dual = lookup_dual_guidelines(gene_key, pheno_key, drug_key, knowledge=svc)
    clinpgx_view = dual.clinpgx
    cpic_view = dual.cpic
    if clinpgx_view is None and cpic_view is None:
        return None

    primary = clinpgx_view or cpic_view
    assert primary is not None
    licence_bits = []
    if clinpgx_view and clinpgx_view.licence_attribution:
        licence_bits.append(clinpgx_view.licence_attribution)
    if cpic_view and cpic_view.licence_attribution:
        licence_bits.append(cpic_view.licence_attribution)
    version = ""
    if clinpgx_view:
        version += f"clinpgx={clinpgx_view.knowledge_source_version or clinpgx_view.guideline_version}"
    if cpic_view:
        version += f";cpic={cpic_view.knowledge_source_version or cpic_view.guideline_version}"

    return PgxRecommendation(
        gene=gene_key,
        phenotype=pheno_key,
        drug=drug_key,
        recommendation_text=primary.recommendation_text,
        strength=primary.strength,
        guideline_version=primary.guideline_version,
        citation=primary.citation,
        licence_attribution=" | ".join(licence_bits) or "ClinPGx / CPIC",
        knowledge_source_version=version.strip(";"),
        cpic_guideline_version=cpic_view.guideline_version if cpic_view else "",
        cpic_recommendation_excerpt=cpic_view.recommendation_text if cpic_view else "",
    )
