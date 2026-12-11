"""Pydantic models for precision treatment route scoring (synthetic workflows)."""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field

DRAFT_NOTICE = "DRAFT — clinician review required"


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
