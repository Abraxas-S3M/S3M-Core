"""Patient /me response contracts (MX-54)."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from src.medical.me.constants import DRAFT_NOTICE, EXECUTION_ENABLED, RELEASED_LABEL

WhenFilter = Literal["upcoming", "past"]
MeChannel = Literal["clinic", "telehealth"]
LayoutDirection = Literal["ltr", "rtl"]


class MePatientSummary(BaseModel):
    id: str
    display_name: str
    mrn: str
    age: Optional[int] = None
    sex: str = "U"


class MePractitionerSummary(BaseModel):
    id: str
    display_name: str
    specialty: str = "General practice"


class MeProfileResponse(BaseModel):
    synthetic: bool = True
    execution_enabled: bool = EXECUTION_ENABLED
    draft_notice: str = DRAFT_NOTICE
    binding_id: str
    actor_id: str
    tenant_id: str
    patient: MePatientSummary
    language_preference: str = "en"
    layout_direction: LayoutDirection = "ltr"


class MeAppointmentItem(BaseModel):
    appointment_id: str
    start: str
    end: str
    channel: MeChannel
    reason: str
    status: str
    practitioner: MePractitionerSummary
    visit_id: Optional[str] = None
    can_join: bool = False
    join_window_notice: Optional[str] = None


class MeAppointmentsResponse(BaseModel):
    synthetic: bool = True
    when: WhenFilter
    draft_notice: str = DRAFT_NOTICE
    items: List[MeAppointmentItem] = Field(default_factory=list)


class MeReleasedItem(BaseModel):
    item_id: str
    kind: str
    title: str
    released_at: str
    locale: str = "en"
    label: str = RELEASED_LABEL
    summary: str = ""


class MeExcludedSource(BaseModel):
    source: str
    reason: str


class MeReleasedResponse(BaseModel):
    synthetic: bool = True
    items: List[MeReleasedItem] = Field(default_factory=list)
    excluded_sources: List[MeExcludedSource] = Field(default_factory=list)


class MeMedicationItem(BaseModel):
    line_id: str
    display_name: str
    dose_text: str = ""
    status: Literal["active", "stopped", "draft"] = "active"
    source: Literal["ehr", "pharmacy", "patient_reported"] = "ehr"
    is_clinical_decision: bool = False


class MeMedicationsResponse(BaseModel):
    synthetic: bool = True
    draft_notice: str = DRAFT_NOTICE
    items: List[MeMedicationItem] = Field(default_factory=list)
    unreconciled_draft_count: int = 0
