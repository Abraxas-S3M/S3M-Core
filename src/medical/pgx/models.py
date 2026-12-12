"""Pydantic models for synthetic pharmacogenomics (PGx) workflows (MX-17)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from src.medical.regulatory.basis import CdsBasis

_DRAFT = "DRAFT — clinician review required"


class PgxPhenotypeSource(str, Enum):
    LAB = "lab"
    PHARMCAT = "pharmcat"


class PgxPhenotype(BaseModel):
    """Resolved computable phenotype for prescribing interaction feeds."""

    gene: str = Field(..., min_length=1, max_length=32)
    diplotype: str = Field(default="", max_length=64)
    phenotype: str = Field(..., min_length=1, max_length=128)
    activity_score: Optional[float] = Field(default=None, ge=0.0, le=3.0)
    source_lab: str = Field(default="", max_length=256)
    called_by: PgxPhenotypeSource
    pharmcat_version: str = Field(default="", max_length=64)
    draft_notice: str = Field(default=_DRAFT)

    @field_validator("gene")
    @classmethod
    def _gene_upper(cls, value: str) -> str:
        return value.strip().upper()


class PgxReviewTask(BaseModel):
    """Human review when lab genotype calling disagrees with PharmCAT."""

    task_id: str
    patient_ref: str
    gene: str
    lab_phenotype: str
    pharmcat_phenotype: str
    status: str = "open"
    draft_notice: str = Field(default=_DRAFT)


class PgxRecommendation(BaseModel):
    gene: str
    phenotype: str
    drug: str
    recommendation_text: str
    strength: str
    guideline_version: str
    citation: str
    licence_attribution: str = ""
    knowledge_source_version: str = ""
    cpic_guideline_version: str = ""
    cpic_recommendation_excerpt: str = ""
    draft_notice: str = Field(default=_DRAFT)
    basis: CdsBasis = Field(default_factory=CdsBasis)


class PgxGuidelineSourceView(BaseModel):
    """One pharmacogenomics guideline source (CPIC or ClinPGx) with version provenance."""

    source_id: str
    recommendation_text: str
    strength: str
    guideline_version: str
    citation: str
    knowledge_source_version: str = ""
    licence_attribution: str = ""
    draft_notice: str = Field(default=_DRAFT)


class PgxDualGuidelineView(BaseModel):
    """Side-by-side CPIC and ClinPGx lookups for reviewer comparison — never auto-prescribes."""

    gene: str
    phenotype: str
    drug: str
    agreement: bool
    clinpgx: Optional[PgxGuidelineSourceView] = None
    cpic: Optional[PgxGuidelineSourceView] = None
    draft_notice: str = Field(default=_DRAFT)


class PgxPatientProfile(BaseModel):
    patient_ref: str
    phenotypes: List[PgxPhenotype] = Field(default_factory=list)
    review_tasks: List[PgxReviewTask] = Field(default_factory=list)
    draft_notice: str = Field(default=_DRAFT)


class PgxVcfRunRequest(BaseModel):
    patient_ref: str = Field(default="synthetic-pgx-001", min_length=1, max_length=128)
    vcf_path: Optional[str] = Field(
        default=None,
        max_length=512,
        description="Engineering-only VCF path; CI must stay under fixtures/medical/pgx.",
    )
    called_by_operator: str = Field(default="synthetic-operator", max_length=128)


class PgxLabObservationRequest(BaseModel):
    patient_ref: str = Field(..., min_length=1, max_length=128)
    observation: Dict[str, Any]


class PgxRecommendationRequest(BaseModel):
    patient_ref: str = Field(default="synthetic-pgx-001", min_length=1, max_length=128)
    gene: str
    phenotype: str
    drug: str


class PgxHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="pgx")
    draft_notice: str = Field(default=_DRAFT)
