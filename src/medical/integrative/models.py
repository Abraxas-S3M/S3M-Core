"""Pydantic models for integrative evidence workflows (synthetic only)."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field

from src.medical.integrative.quality import ProductQuality
from src.medical.integrative.route_inputs import RouteInputs
from src.medical.integrative.score import IntegrativeAssessment
from src.medical.literature.models import DRAFT_NOTICE
from src.medical.grounding.models import GroundedAnswerResult
from src.medical.regulatory.basis import CdsBasis


class IntegrativeHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="integrative")
    draft_notice: str = Field(default=DRAFT_NOTICE)


class EvaluateInterventionRequest(BaseModel):
    intervention_id: str = Field(..., min_length=1, max_length=128)
    patient_ref: str = Field(default="synthetic-demo", max_length=128)
    product_quality: Optional[ProductQuality] = None
    gather_sources: bool = Field(default=True)


class EvaluateInterventionResponse(BaseModel):
    assessment: IntegrativeAssessment
    route_input_preview: RouteInputs
    draft_notice: str = Field(default=DRAFT_NOTICE)
    basis: CdsBasis = Field(default_factory=CdsBasis)
    grounded_answer: GroundedAnswerResult | None = None


class InterventionListResponse(BaseModel):
    intervention_ids: List[str] = Field(default_factory=list)
    draft_notice: str = Field(default=DRAFT_NOTICE)


class IntegrativeAssessmentsResponse(BaseModel):
    assessments: List[IntegrativeAssessment] = Field(default_factory=list)
    draft_notice: str = Field(default=DRAFT_NOTICE)
