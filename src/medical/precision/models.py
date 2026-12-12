"""Pydantic models for precision diagnostics (MX-20) and treatment route scoring (MX-21)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from src.medical.disease_knowledge.models import RareDiseaseConsideration
from src.medical.grounding.models import GroundedAnswerResult
from src.medical.regulatory.basis import CdsBasis

DRAFT_NOTICE = "DRAFT — clinician review required"
DECISION_SUPPORT_LABEL = "Decision support, not a diagnosis"


class SourceFactRef(BaseModel):
    """Provenance pointer into Evidence Twin feeds or domain stores — never free-text PHI."""

    fact_id: str = Field(..., min_length=1, max_length=256)
    domain: str = Field(..., min_length=1, max_length=64)
    resource_type: str = Field(default="Fact", max_length=64)
    detail: str = Field(default="", max_length=512)


class SignatureSection(BaseModel):
    section_key: str
    summary: str
    source_facts: List[SourceFactRef] = Field(default_factory=list)
    payload: Dict[str, Any] = Field(default_factory=dict)


class PersonalHealthSignature(BaseModel):
    patient_id: str
    assembled_at: str
    draft_notice: str = DRAFT_NOTICE
    integration_gaps: List[str] = Field(default_factory=list)
    sections: List[SignatureSection] = Field(default_factory=list)


class DifferentialDxRow(BaseModel):
    dx_id: str
    probability: float
    contributions: List[str] = Field(default_factory=list)
    source: Optional[str] = Field(default=None, max_length=64)


class NextBestTestRow(BaseModel):
    test_id: str
    expected_information_gain_bits: float


class FindingProvenance(BaseModel):
    finding_id: str
    present: Optional[bool] = None
    source_facts: List[SourceFactRef] = Field(default_factory=list)


class NumericDifferentialSnapshot(BaseModel):
    """Immutable R4 output — narrative drafts must not alter this structure."""

    table_id: str
    table_version: str
    other_mass: float
    conditional_independence_assumption: bool
    differential: List[DifferentialDxRow]
    next_best_tests: List[NextBestTestRow]
    missing_findings: List[str] = Field(default_factory=list)
    digest: str


class PersonalizedDiagnosticProfile(BaseModel):
    patient_id: str
    draft_notice: str = DRAFT_NOTICE
    decision_support_label: str = DECISION_SUPPORT_LABEL
    numeric: NumericDifferentialSnapshot
    finding_provenance: List[FindingProvenance] = Field(default_factory=list)
    narrative_draft: Optional[str] = None
    inference_used: bool = False
    basis: CdsBasis = Field(default_factory=CdsBasis)
    rare_disease_considerations: List[RareDiseaseConsideration] = Field(default_factory=list)


class DifferentialRequest(BaseModel):
    table_id: str = Field(default="synthetic_respiratory_v1", min_length=1, max_length=128)
    findings: Dict[str, Optional[bool]] = Field(default_factory=dict)
    finding_provenance: Dict[str, List[SourceFactRef]] = Field(default_factory=dict)
    request_narrative: bool = False


class RouteCandidateSpec(BaseModel):
    route_id: str = Field(..., min_length=1, max_length=128)
    label: str = Field(..., min_length=1, max_length=256)
    domain: str = Field(..., min_length=1, max_length=64)
    role: str = Field(..., min_length=1, max_length=32)
    certainty: str = Field(..., description="HIGH | MODERATE | LOW | VERY_LOW")
    traditional_use_only: bool = False
    interaction_items: List[str] = Field(default_factory=list)
    route_tokens: List[str] = Field(default_factory=list)
    expected_benefit: float = Field(default=0.5, ge=0.0, le=1.0)
    feasibility: float = Field(default=0.7, ge=0.0, le=1.0)
    data_completeness: float = Field(default=0.8, ge=0.0, le=1.0)
    evidence_consistency: float = Field(default=0.8, ge=0.0, le=1.0)
    pending_inputs: List[str] = Field(default_factory=list)
    product_quality_verified: Optional[bool] = None
    personal_fit_override: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    source: str = Field(default="clinician", description="guideline | clinician | integrative | patient_interest")


class ScoreRoutesRequest(BaseModel):
    tenant_id: str = Field(default="default", min_length=1, max_length=64)
    phenotypes: Dict[str, str] = Field(default_factory=dict)
    patient_conditions: List[str] = Field(default_factory=list)
    include_integrative: bool = True
    include_patient_interests: bool = True
    candidates: List[RouteCandidateSpec] = Field(..., min_length=1, max_length=32)


class RouteScoreSummary(BaseModel):
    score_id: str
    route_id: str
    label: str
    status: str
    score: Optional[int] = None
    ci_low: Optional[int] = None
    ci_high: Optional[int] = None
    role: str = ""
    ceiling: Optional[int] = None
    capped: bool = False
    dimensions: Dict[str, float] = Field(default_factory=dict)
    weights_version: str
    inputs_hash: str
    draft_notice: str = DRAFT_NOTICE


class ScoreRoutesResponse(BaseModel):
    patient_id: str
    ranked: List[RouteScoreSummary]
    draft_notice: str = DRAFT_NOTICE
    basis: CdsBasis = Field(default_factory=CdsBasis)


class RouteExplanationResponse(BaseModel):
    score_id: str
    patient_id: str
    route_id: str
    label: str
    status: str
    score: Optional[int] = None
    role: str = ""
    ceiling: Optional[int] = None
    capped: bool = False
    dimensions: Dict[str, float] = Field(default_factory=dict)
    reasons: List[str] = Field(default_factory=list)
    would_change: List[str] = Field(default_factory=list)
    weights_version: str
    weights_approver: str
    weights_effective_date: str
    inputs_hash: str
    draft_notice: str = DRAFT_NOTICE
    basis: CdsBasis = Field(default_factory=CdsBasis)
    grounded_answer: GroundedAnswerResult | None = None


class OutcomeUpdateRequest(BaseModel):
    route_id: str = Field(..., min_length=1, max_length=128)
    prior_mean: float = 0.0
    prior_sd: float = Field(default=4.0, gt=0)
    before: List[float] = Field(..., min_length=1, max_length=64)
    after: List[float] = Field(..., min_length=1, max_length=64)
    measurement_sd: float = Field(default=6.0, gt=0)
    lower_is_better: bool = True


class OutcomeUpdateResponse(BaseModel):
    route_id: str
    personal_fit: float
    prob_benefit: float
    n_pairs: int
    draft_notice: str = DRAFT_NOTICE
