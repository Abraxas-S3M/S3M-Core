"""Pydantic models for disease knowledge (MX-52)."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field

DRAFT_NOTICE = "DRAFT — clinician review required"


class MatchedPhenotype(BaseModel):
    hpo_id: str
    label: str
    in_patient: bool = True
    in_disease_profile: bool = True


class RareDiseaseConsideration(BaseModel):
    """Phenotype-ranked rare disease — separate from curated LR table rows."""

    disease_id: str
    label: str
    similarity_score: float = Field(ge=0.0, le=1.0)
    matched_phenotypes: List[MatchedPhenotype] = Field(default_factory=list)
    orpha_id: Optional[str] = None
    icd11_code: Optional[str] = None
    icd10_code: Optional[str] = None
    genes: List[str] = Field(default_factory=list)
    pretest_suggestion: float = Field(default=1e-5, gt=0.0, lt=1.0)
    source: str = Field(default="phenotype_similarity")
    draft_notice: str = DRAFT_NOTICE


class DiseaseKnowledgeHealthResponse(BaseModel):
    status: str = "ok"
    disease_count: int = 0
    phenotype_count: int = 0
    store_path: str = ""
    draft_notice: str = DRAFT_NOTICE


class PhenotypeRankRequest(BaseModel):
    patient_hpo_ids: List[str] = Field(default_factory=list)
    symptom_texts: List[str] = Field(default_factory=list)
    limit: int = Field(default=10, ge=1, le=50)
