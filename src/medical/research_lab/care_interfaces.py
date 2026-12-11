"""Care-surface input contracts — enforced types until MX-21 RouteInput lands in precision."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import Field, field_validator

from src.medical.research_lab.firewall import (
    CareSafeModel,
    CareSurface,
    ResearchLabOutputRef,
    assert_care_safe_payload,
)


class PrecisionRouteInput(CareSafeModel):
    """R3 treatment route scoring input (MX-21) — excludes molecular hypothesis handles."""

    patient_ref: str = Field(..., min_length=1, max_length=128)
    medication_codes: List[str] = Field(default_factory=list)
    evidence_bundle_id: Optional[str] = None


class CdsCardDraft(CareSafeModel):
    """Clinician decision support card payload — research hypotheses stay off the card."""

    card_id: str
    title: str
    body_lines: List[str] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)


class PatientViewPayload(CareSafeModel):
    """Redacted patient timeline / companion slice — no embedded experiment outputs."""

    patient_ref: str
    sections: List[Dict[str, Any]] = Field(default_factory=list)


class ReportCareInput(CareSafeModel):
    """Report generation guardrail wrapper."""

    patient_ref: str
    fact_source_refs: List[str] = Field(default_factory=list)

    @field_validator("fact_source_refs")
    @classmethod
    def _guard_sources(cls, refs: List[str]) -> List[str]:
        for ref in refs:
            assert_care_safe_payload({"source_ref": ref}, surface=CareSurface.REPORT)
        return refs


def precision_route_input_from_mapping(raw: Dict[str, Any]) -> PrecisionRouteInput:
    """Parse and firewall-check route input (used by precision when MX-21 merges)."""
    assert_care_safe_payload(raw, surface=CareSurface.PRECISION_ROUTE)
    return PrecisionRouteInput.model_validate(raw)


def reject_research_output_ref(ref: ResearchLabOutputRef, *, surface: CareSurface) -> None:
    """Explicit rejection when a typed research handle is passed to care code."""
    raise TypeError(
        f"{surface.value} cannot accept ResearchLabOutputRef output_id={ref.output_id}"
    )
