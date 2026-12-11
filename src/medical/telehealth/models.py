"""Telehealth domain models — visit lifecycle, participants, and compliance context."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

SOAPSectionName = Literal["subjective", "objective", "assessment", "plan"]


class VisitType(str, Enum):
    VIDEO = "video"
    AUDIO_ONLY = "audio_only"
    ASYNC_EVISIT = "async_evisit"
    ECONSULT = "econsult"
    MULTI_PARTY = "multi_party"


class VisitStatus(str, Enum):
    REQUESTED = "requested"
    SCHEDULED = "scheduled"
    CHECKED_IN = "checked_in"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    NO_SHOW = "no_show"
    CANCELLED = "cancelled"


class ParticipantRole(str, Enum):
    CLINICIAN = "clinician"
    PATIENT = "patient"
    INTERPRETER = "interpreter"
    CAREGIVER = "caregiver"


class Participant(BaseModel):
    participant_id: str = Field(..., min_length=1, max_length=128)
    role: ParticipantRole
    display_name: str = Field(..., min_length=1, max_length=256)


class VisitRecord(BaseModel):
    visit_id: str
    tenant_id: str
    patient_id: str
    clinician_id: str
    visit_type: VisitType
    status: VisitStatus
    scheduled_at: Optional[str] = None
    evidence_twin_patient_id: Optional[str] = None
    pet_fact_refs: List[str] = Field(default_factory=list)
    participants: List[Participant] = Field(default_factory=list)
    fhir_encounter: Optional[Dict[str, Any]] = None
    room_name: Optional[str] = None
    recording_enabled: bool = False
    created_at: str
    updated_at: str


class ComplianceOutcome(str, Enum):
    OK = "ok"
    WARN = "warn"
    BLOCK = "block"


class ComplianceRuleResult(BaseModel):
    rule_id: str
    outcome: ComplianceOutcome
    message: str
    citations: List[str] = Field(default_factory=list)
    legal_review_required: bool = True


class PrevisitQuestionnaire(BaseModel):
    visit_id: str
    responses: Dict[str, str] = Field(default_factory=dict)
    completed_at: Optional[str] = None


class VisitBriefDraft(BaseModel):
    visit_id: str
    label: str = "DRAFT — clinician review required"
    summary: str
    citations: List[str] = Field(default_factory=list)
    inference_used: bool = False


class AfterVisitSummaryDraft(BaseModel):
    visit_id: str
    locale: str
    label: str = "DRAFT — clinician review required"
    summary: str
    clinician_signed_off: bool = False
    signed_off_by: Optional[str] = None
    signed_off_at: Optional[str] = None
    released_at: Optional[str] = None


class TranscriptSpan(BaseModel):
    """Time-bounded slice of visit audio — cited by ambient SOAP drafts for auditability."""

    span_id: str = Field(..., min_length=1, max_length=64)
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=0)
    text: str = Field(..., min_length=1, max_length=16_384)
    speaker: Optional[str] = Field(default=None, max_length=64)


class VisitTranscript(BaseModel):
    visit_id: str
    full_text: str
    spans: List[TranscriptSpan] = Field(default_factory=list)
    created_at: str
    audio_retained: bool = False
    audio_deleted_at: Optional[str] = None


class CitedStatement(BaseModel):
    text: str = Field(..., min_length=1, max_length=4096)
    transcript_span_ids: List[str] = Field(default_factory=list)
    evidence_fact_refs: List[str] = Field(default_factory=list)


class SoapSection(BaseModel):
    section: SOAPSectionName
    statements: List[CitedStatement] = Field(default_factory=list)


class VisitNoteDraft(BaseModel):
    """SOAP visit note draft — every retained statement must cite transcript or Evidence Twin facts."""

    visit_id: str
    label: str = "DRAFT — clinician review required"
    sections: List[SoapSection] = Field(default_factory=list)
    inference_used: bool = False
    clinician_edits: Dict[SOAPSectionName, str] = Field(default_factory=dict)
    clinician_signed_off: bool = False
    signed_off_by: Optional[str] = None
    signed_off_at: Optional[str] = None


def utc_now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
