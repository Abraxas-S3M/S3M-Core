"""Pydantic models for precision engine UI payloads (MX-22; engine data from MX-21 when merged)."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

_DRAFT = "DRAFT — clinician review required"

GateLabel = Literal["HOLD", "DO NOT USE"]


class MarkerSummary(BaseModel):
    gene: str
    variant: str
    effect: str


class SignatureSummary(BaseModel):
    title: str
    summary: str
    markers: List[MarkerSummary] = Field(default_factory=list)


class DifferentialItem(BaseModel):
    hypothesis_id: str
    label: str
    probability: float = Field(ge=0.0, le=1.0)


class NextBestTest(BaseModel):
    name: str
    rationale: str


class CitationRef(BaseModel):
    id: str
    label: str


class DimensionScore(BaseModel):
    dimension: str
    weight: float
    score: float
    citations: List[CitationRef] = Field(default_factory=list)


class ScoreSensitivity(BaseModel):
    factor: str
    direction: Literal["increase", "decrease"]
    magnitude: Literal["small", "moderate", "large"]


class TreatmentRouteRow(BaseModel):
    route_id: str
    name: str
    role_label: str
    score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    gate: Optional[GateLabel] = None
    dimension_breakdown: List[DimensionScore] = Field(default_factory=list)
    score_sensitivity: List[ScoreSensitivity] = Field(default_factory=list)


class PatientOptionPlain(BaseModel):
    route_id: str
    title: str
    status: Literal["proven", "proven_with_monitoring", "unproven", "unsafe", "hold"]


class PatientExplanationLocale(BaseModel):
    headline: str
    proven: List[str]
    unproven: List[str]
    unsafe: List[str]
    options_plain: List[PatientOptionPlain]
    approval_required_notice: str


class ClinicianPrecisionView(BaseModel):
    case_id: str
    draft_notice: str = _DRAFT
    signature: SignatureSummary
    differential: List[DifferentialItem]
    remainder_probability: float = Field(ge=0.0, le=1.0)
    next_best_test: NextBestTest
    ceiling_score: float = Field(ge=0.0, le=1.0)
    routes: List[TreatmentRouteRow]


class PatientPrecisionView(BaseModel):
    case_id: str
    locale: str
    clinician_approved: bool
    draft_notice: str = _DRAFT
    explanation: PatientExplanationLocale


class PatientReleaseRecord(BaseModel):
    case_id: str
    approved: bool
    approved_at: Optional[str] = None
    approved_by: Optional[str] = None
