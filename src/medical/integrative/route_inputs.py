"""MX-21 hook — RouteInputs emitted after integrative assessment (synthetic engineering)."""

from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field

from src.medical.integrative.score import IntegrativeAssessment
from src.medical.literature.models import DRAFT_NOTICE


class RouteInput(BaseModel):
    """One comparable route entry for the precision routing engine (MX-21)."""

    route_id: str
    intervention_id: str
    domain: str
    display_name: str
    evidence_grade: str
    quality_screen: str
    safety_status: str
    disposition: str
    source_refs: List[str] = Field(default_factory=list)
    draft_notice: str = Field(default=DRAFT_NOTICE)


class RouteInputs(BaseModel):
    """Bundle consumed by MX-21 route ranking (not implemented in this prompt)."""

    patient_ref: str = Field(default="synthetic")
    routes: List[RouteInput] = Field(default_factory=list)
    draft_notice: str = Field(default=DRAFT_NOTICE)


def to_route_inputs(
    *,
    patient_ref: str,
    interventions: List[tuple[str, str, IntegrativeAssessment]],
) -> RouteInputs:
    routes: List[RouteInput] = []
    for display_name, intervention_id, assessment in interventions:
        routes.append(
            RouteInput(
                route_id=f"route-{intervention_id}",
                intervention_id=intervention_id,
                domain=assessment.domain,
                display_name=display_name,
                evidence_grade=assessment.evidence_grade,
                quality_screen=assessment.quality_screen,
                safety_status=assessment.safety_screen.status,
                disposition=assessment.overall_recommendation,
                source_refs=assessment.source_refs,
            )
        )
    return RouteInputs(patient_ref=patient_ref, routes=routes)
