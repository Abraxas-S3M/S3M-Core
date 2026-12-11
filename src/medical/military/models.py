"""Pydantic models for synthetic military health workflows (MX-27)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

DRAFT_NOTICE = "DRAFT — clinician review required"
K_ANONYMITY_MIN = 11


class ExposureEvent(BaseModel):
    """Deployment or occupational exposure suitable for surveillance mapping."""

    event_id: str = Field(..., min_length=1, max_length=64)
    location: str = Field(..., min_length=1, max_length=256)
    period_start: str = Field(..., min_length=4, max_length=40)
    period_end: str = Field(..., min_length=4, max_length=40)
    agent_class: str = Field(..., min_length=1, max_length=64)
    source: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Provenance such as iler_export, occupational_log, clinician_entry",
    )
    confidence: float = Field(..., ge=0.0, le=1.0)


class SurveillanceProtocolRef(BaseModel):
    protocol_id: str
    title: str
    screening_interval_months: int = Field(..., ge=1, le=120)


class ExposureSignatureContribution(BaseModel):
    """Privacy-conscious exposure fingerprint fed into the military health Signature."""

    patient_ref: str
    exposure_fingerprints: List[str] = Field(
        default_factory=list,
        description="Stable hashes — no raw geo strings in downstream commander views",
    )
    recommended_protocols: List[SurveillanceProtocolRef] = Field(default_factory=list)
    draft_notice: str = Field(default=DRAFT_NOTICE)


class ReadinessBucketCounts(BaseModel):
    """Aggregate readiness tallies — counts only, never diagnosis labels."""

    overdue_screenings: Optional[int] = None
    profile_limited: Optional[int] = None
    immunization_overdue: Optional[int] = None
    dental_overdue: Optional[int] = None


class UnitReadinessAggregate(BaseModel):
    unit_id: str
    headcount: int
    k_anonymity_min: int = K_ANONYMITY_MIN
    k_anonymity_met: bool
    counts: ReadinessBucketCounts
    suppressed_reason: Optional[str] = None
    draft_notice: str = Field(default=DRAFT_NOTICE)


class EvidenceCitation(BaseModel):
    citation_id: str
    source_type: str
    source_ref: str
    label: str = Field(..., max_length=512)


class TimelineEntry(BaseModel):
    entry_id: str
    kind: str
    occurred_at: str
    summary: str = Field(..., max_length=512)
    citations: List[EvidenceCitation] = Field(default_factory=list)


class FunctionalLimitRef(BaseModel):
    limit_id: str
    domain: str
    description: str = Field(..., max_length=512)
    citations: List[EvidenceCitation] = Field(default_factory=list)


class MedicalBoardCondition(BaseModel):
    """Clinician-only condition row — must not be exposed to commander aggregate roles."""

    condition_id: str
    code_system: str
    code: str
    display: str = Field(..., max_length=256)
    citations: List[EvidenceCitation] = Field(default_factory=list)


class MedicalBoardPacket(BaseModel):
    packet_id: str
    patient_ref: str
    timeline: List[TimelineEntry] = Field(default_factory=list)
    exposures: List[ExposureEvent] = Field(default_factory=list)
    conditions: List[MedicalBoardCondition] = Field(default_factory=list)
    functional_limits: List[FunctionalLimitRef] = Field(default_factory=list)
    draft_notice: str = Field(default=DRAFT_NOTICE)


class CommanderBoardSummary(BaseModel):
    """Board packet with diagnoses stripped — commanders complete readiness planning only."""

    packet_id: str
    patient_ref: str
    timeline: List[TimelineEntry] = Field(default_factory=list)
    exposure_count: int = 0
    functional_limit_count: int = 0
    draft_notice: str = Field(default=DRAFT_NOTICE)


class MilitaryHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="military")
    draft_notice: str = Field(default=DRAFT_NOTICE)


class MemberReadinessRow(BaseModel):
    """Internal row — never returned on commander-facing APIs."""

    member_id: str
    unit_id: str
    overdue_screenings: int = 0
    profile_limited: int = 0
    immunization_overdue: int = 0
    dental_overdue: int = 0
    diagnosis_codes: List[str] = Field(default_factory=list)


def public_dict_without_diagnosis(obj: BaseModel) -> Dict[str, Any]:
    data = obj.model_dump()
    data.pop("conditions", None)
    data.pop("diagnosis_codes", None)
    return data
