"""Unified integrative score — R1 certainty + quality screen + safety pointers."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field

from src.medical.integrative.quality import ProductQuality, QualityScreenResult, screen_product_quality
from src.medical.integrative.registry import Intervention
from src.medical.integrative.sources import IntegrativeSourceBundle
from src.medical.integrative.traditional import TraditionalUseRecord
from src.medical.literature.models import DRAFT_NOTICE, EvidenceSummary


class SafetyScreenSummary(BaseModel):
    status: str = Field(default="documented")
    refs: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class EmaRegulatorySummary(BaseModel):
    status: str = Field(description="well_established_use | traditional_use | other")
    monograph_id: str = ""
    url: str = ""
    summary: str = ""
    draft_notice: str = Field(default=DRAFT_NOTICE)


class IntegrativeAssessment(BaseModel):
    intervention_id: str
    domain: str
    evidence_grade: str
    evidence_reasons: List[str] = Field(default_factory=list)
    quality_screen: str
    quality_reasons: List[str] = Field(default_factory=list)
    safety_screen: SafetyScreenSummary
    traditional_use: List[dict] = Field(default_factory=list)
    ema_regulatory: Optional[EmaRegulatorySummary] = None
    knowledge_tiers: List[str] = Field(default_factory=list)
    source_refs: List[str] = Field(default_factory=list)
    overall_recommendation: str = Field(
        description="clinician-facing disposition: proceed, hold, or review",
    )
    draft_notice: str = Field(default=DRAFT_NOTICE)


def _best_evidence_grade(summaries: List[EvidenceSummary]) -> tuple[str, List[str]]:
    if not summaries:
        return "very_low", ["no graded evidence summaries attached"]
    order = {"high": 4, "moderate": 3, "low": 2, "very_low": 1}
    best = max(summaries, key=lambda s: order.get(s.certainty, 0))
    return best.certainty, list(best.reasons)


def assess_intervention(
    intervention: Intervention,
    *,
    product_quality: Optional[ProductQuality] = None,
    sources: Optional[IntegrativeSourceBundle] = None,
    traditional_records: Optional[List[TraditionalUseRecord]] = None,
) -> IntegrativeAssessment:
    grade, grade_reasons = _best_evidence_grade(intervention.evidence_summaries)
    trad = traditional_records or []
    traditional_payload = [
        {
            "heading": rec.display_heading(),
            "narrative": rec.narrative,
            "citation": rec.source_citation,
            "record_id": rec.record_id,
        }
        for rec in trad
    ]

    quality = product_quality or ProductQuality()
    q_result, q_reasons = screen_product_quality(
        domain=intervention.domain,
        quality=quality,
        is_manufactured=intervention.is_manufactured_product,
    )

    safety = SafetyScreenSummary(
        refs=list(intervention.safety_refs),
        notes=[],
    )
    if intervention.safety_refs:
        safety.status = "screened"
    else:
        safety.status = "incomplete"
        safety.notes.append("no safety_refs on intervention — clinician must verify")

    source_refs: List[str] = list(intervention.safety_refs)
    ema_summary: Optional[EmaRegulatorySummary] = None
    knowledge_tiers: List[str] = []
    if sources:
        source_refs.extend(sources.all_source_ids())
        knowledge_tiers = list(sources.knowledge_tiers)
        if sources.ema_herbal_monograph_links:
            link = sources.ema_herbal_monograph_links[0]
            ema_summary = EmaRegulatorySummary(
                status=sources.ema_regulatory_status or "other",
                monograph_id=link.record_id,
                url=link.url,
                summary=sources.ema_regulatory_summary or f"EMA HMPC monograph — {link.record_id}",
            )

    overall = "review"
    if q_result == QualityScreenResult.HOLD:
        overall = "hold"
    elif q_result == QualityScreenResult.PASS and grade in {"high", "moderate"}:
        overall = "proceed_with_caution"
    elif q_result == QualityScreenResult.PASS:
        overall = "review"

    return IntegrativeAssessment(
        intervention_id=intervention.id,
        domain=intervention.domain.value,
        evidence_grade=grade,
        evidence_reasons=grade_reasons,
        quality_screen=q_result.value,
        quality_reasons=q_reasons,
        safety_screen=safety,
        traditional_use=traditional_payload,
        ema_regulatory=ema_summary,
        knowledge_tiers=knowledge_tiers,
        source_refs=sorted(set(source_refs)),
        overall_recommendation=overall,
    )
