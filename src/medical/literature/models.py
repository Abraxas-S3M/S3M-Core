"""Pydantic models for literature query workflows (synthetic PHS only)."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from src.medical.regulatory.basis import CdsBasis

DRAFT_NOTICE = "DRAFT — clinician review required"


class PersonalHealthSignature(BaseModel):
    """Synthetic patient context driving literature query construction."""

    patient_id: str = Field(default="synthetic-demo", max_length=128)
    conditions: List[str] = Field(default_factory=list)
    genotype: List[str] = Field(default_factory=list)
    medications: List[str] = Field(default_factory=list)
    supplements: List[str] = Field(default_factory=list)
    outcome_focus: Optional[str] = Field(default=None, max_length=256)


class RetrievedRecord(BaseModel):
    """One normalized literature or label record from a knowledge source."""

    ref_id: str = Field(..., min_length=1, max_length=128)
    source: Literal["pubmed", "clinicaltrials", "dailymed"]
    title: str = ""
    abstract: str = ""
    publication_types: List[str] = Field(default_factory=list)
    mesh_terms: List[str] = Field(default_factory=list)
    section: str = ""
    url: str = ""
    licence: str = ""
    retrieved_at: str = ""
    source_version: str = ""
    content_sha256: str = ""


class EvidenceSummary(BaseModel):
    evidence_id: str
    route: str
    outcome: str
    population: str
    certainty: str
    reasons: List[str] = Field(default_factory=list)
    pmids: List[str] = Field(default_factory=list)
    retrieved_at: str
    extraction_method: Literal["rules", "gateway"] = "rules"


class LiteratureQueryRequest(BaseModel):
    phs: PersonalHealthSignature
    tenant_id: str = Field(default="tenant-alpha-synthetic", max_length=128)


class LiteratureQueryResponse(BaseModel):
    query_id: str
    draft_notice: str = DRAFT_NOTICE
    retrieval_refs: List[str] = Field(default_factory=list)
    summaries: List[EvidenceSummary] = Field(default_factory=list)
    answer_text: str = ""
    answer_citations: List[str] = Field(default_factory=list)
    basis: CdsBasis = Field(default_factory=CdsBasis)


class LiteratureEvidenceResponse(BaseModel):
    summary: EvidenceSummary
    records: List[RetrievedRecord] = Field(default_factory=list)
    draft_notice: str = DRAFT_NOTICE
    basis: CdsBasis = Field(default_factory=CdsBasis)
