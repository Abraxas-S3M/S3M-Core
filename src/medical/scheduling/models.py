"""FHIR-aligned scheduling models — synthetic booking, waitlists, and care-team templates."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from src.medical.scheduling.worklist_models import AppointmentWorklistMeta

DRAFT_NOTICE = "DRAFT — clinician review required"


class VisitModality(str, Enum):
    IN_PERSON = "in_person"
    VIRTUAL = "virtual"


class ScheduledVisitType(str, Enum):
    PRIMARY_CARE = "primary_care"
    SPECIALTY = "specialty"
    FOLLOW_UP = "follow_up"


class SlotStatus(str, Enum):
    FREE = "free"
    HELD = "held"
    BUSY = "busy"
    UNAVAILABLE = "unavailable"


class AppointmentStatus(str, Enum):
    PROPOSED = "proposed"
    PENDING = "pending"
    BOOKED = "booked"
    ARRIVED = "arrived"
    CANCELLED = "cancelled"
    FULFILLED = "fulfilled"
    WAITLIST_OFFERED = "waitlist_offered"


class WaitlistStatus(str, Enum):
    ACTIVE = "active"
    OFFERED = "offered"
    FULFILLED = "fulfilled"
    WITHDRAWN = "withdrawn"


class WeeklyBlock(BaseModel):
    """Local-time window on a given weekday (0=Monday per ISO)."""

    day_of_week: int = Field(ge=0, le=6)
    start_local: str = Field(description="HH:MM in schedule timezone")
    end_local: str = Field(description="HH:MM in schedule timezone")


class AvailabilityTemplate(BaseModel):
    template_id: str
    schedule_id: str
    practitioner_id: str
    timezone: str = "UTC"
    slot_duration_minutes: int = Field(default=30, ge=5, le=240)
    weekly_blocks: List[WeeklyBlock] = Field(default_factory=list)
    valid_from: str
    valid_until: Optional[str] = None
    visit_types: List[ScheduledVisitType] = Field(default_factory=lambda: list(ScheduledVisitType))
    modalities: List[VisitModality] = Field(default_factory=lambda: list(VisitModality))
    languages: List[str] = Field(default_factory=lambda: ["en"])
    interpreter_available: bool = False


class ScheduleRecord(BaseModel):
    schedule_id: str
    tenant_id: str
    practitioner_id: str
    actor_type: str = Field(default="Practitioner")
    timezone: str = "UTC"
    service_category: str = "outpatient"
    active: bool = True


class SlotRecord(BaseModel):
    slot_id: str
    schedule_id: str
    status: SlotStatus
    start: str
    end: str
    timezone: str
    visit_types: List[ScheduledVisitType] = Field(default_factory=list)
    modalities: List[VisitModality] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)
    interpreter_available: bool = False
    appointment_id: Optional[str] = None


class BookingRequirements(BaseModel):
    visit_type: ScheduledVisitType
    modality: VisitModality
    language: str = "en"
    interpreter_needed: bool = False


class AppointmentRecord(BaseModel):
    appointment_id: str
    tenant_id: str
    patient_id: str
    practitioner_id: str
    schedule_id: str
    slot_id: str
    status: AppointmentStatus
    start: str
    end: str
    timezone: str
    visit_type: ScheduledVisitType
    modality: VisitModality
    language: str
    interpreter_needed: bool
    telehealth_visit_id: Optional[str] = None
    waitlist_entry_id: Optional[str] = None
    reminder_rule_id: Optional[str] = None
    fhir_appointment: Dict[str, Any] = Field(default_factory=dict)
    draft_notice: str = Field(default=DRAFT_NOTICE)
    worklist_meta: Optional[AppointmentWorklistMeta] = None


class WaitlistEntry(BaseModel):
    entry_id: str
    tenant_id: str
    patient_id: str
    schedule_id: str
    practitioner_id: str
    requirements: BookingRequirements
    status: WaitlistStatus = WaitlistStatus.ACTIVE
    position: int
    created_at: str
    offered_slot_id: Optional[str] = None
    offered_appointment_id: Optional[str] = None


class SchedulingHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="scheduling")
    draft_notice: str = Field(default=DRAFT_NOTICE)
