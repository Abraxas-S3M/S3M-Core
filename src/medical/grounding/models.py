"""Pydantic models for evidence grounding (MX-51)."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.medical.regulatory.basis import CdsBasis

DRAFT_NOTICE = "DRAFT — clinician review required"


class GroundingContext(BaseModel):
    """Optional structured hints — synthetic tokens only, never raw PHI."""

    conditions: List[str] = Field(default_factory=list)
    medications: List[str] = Field(default_factory=list)
    supplements: List[str] = Field(default_factory=list)
    genotype: List[str] = Field(default_factory=list)


class EvidenceItem(BaseModel):
    ref: str = Field(..., min_length=1, max_length=256)
    citation_ref: str = Field(..., min_length=1, max_length=256)
    source_id: str = Field(..., min_length=1, max_length=64)
    record_id: str = Field(..., min_length=1, max_length=128)
    snippet: str = ""
    tier: int = Field(default=5, ge=1, le=10)
    licence: str = ""
    content_sha256: str = ""
    certainty: str = "unknown"
    recency_year: Optional[int] = None
    url: str = ""


class EvidencePack(BaseModel):
    question: str
    planned_queries: Dict[str, str] = Field(default_factory=dict)
    domains: List[str] = Field(default_factory=list)
    items: List[EvidenceItem] = Field(default_factory=list)
    draft_notice: str = DRAFT_NOTICE

    @property
    def refs(self) -> List[str]:
        return [item.ref for item in self.items]

    @property
    def citation_refs(self) -> List[str]:
        return [item.citation_ref for item in self.items]


class GroundedClaim(BaseModel):
    text: str = Field(..., max_length=16_384)
    citations: List[str] = Field(default_factory=list)


class GroundedAnswerResult(BaseModel):
    abstained: bool = False
    abstain_reason: str = ""
    claims: List[GroundedClaim] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)
    extraction_method: Literal["extractive", "gateway", "none"] = "none"
    draft_notice: str = DRAFT_NOTICE
    basis: CdsBasis = Field(default_factory=CdsBasis)


class GroundingAskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2048)
    context: GroundingContext = Field(default_factory=GroundingContext)
    domains: List[str] = Field(default_factory=lambda: ["literature", "drugs", "trials"])
    tenant_id: str = Field(default="tenant-alpha-synthetic", max_length=128)
    patient_ref: str = Field(default="synthetic-demo", max_length=128)


class GroundingAskResponse(BaseModel):
    pack: EvidencePack
    answer: GroundedAnswerResult
    draft_notice: str = DRAFT_NOTICE


class EvalQuestionCase(BaseModel):
    """Synthetic eval row — expected refs are subset checks, not exhaustive retrieval."""

    case_id: str
    question: str
    context: GroundingContext = Field(default_factory=GroundingContext)
    domains: List[str] = Field(default_factory=list)
    expected_refs: List[str] = Field(default_factory=list)
    should_abstain: bool = False
    notes: str = ""
