"""Clinician worklist API contracts (MX-53 — FE-11)."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

WorklistChannel = Literal["clinic", "telehealth"]
WorklistStatus = Literal[
    "scheduled",
    "checked_in",
    "in_room",
    "telehealth_waiting",
    "completed",
    "cancelled",
]
FlagKind = Literal[
    "critical_result",
    "abnormal_result",
    "interaction",
    "draft_ready",
    "pregnancy",
    "precision",
]
FlagSeverity = Literal["critical", "warning", "info"]


class WorklistPatient(BaseModel):
    id: str
    display_name: str
    age: int
    sex: str
    mrn: str


class WorklistFlag(BaseModel):
    kind: FlagKind
    label: str
    severity: FlagSeverity


class WorklistItem(BaseModel):
    appointment_id: str
    start: str
    patient: WorklistPatient
    reason: str
    channel: WorklistChannel
    status: WorklistStatus
    flags: List[WorklistFlag] = Field(default_factory=list)
    visit_id: Optional[str] = None


class WorklistClinician(BaseModel):
    id: str
    display_name: str
    specialty: str


class WorklistCounts(BaseModel):
    total: int
    telehealth: int
    drafts_pending: int
    critical_results: int


class WorklistResponse(BaseModel):
    date: str
    clinician: WorklistClinician
    synthetic: bool = True
    items: List[WorklistItem]
    counts: WorklistCounts


class AppointmentWorklistMeta(BaseModel):
    """Optional scheduling metadata persisted on synthetic demo appointments."""

    reason: str = "Synthetic visit"
    worklist_status: WorklistStatus = "scheduled"
    patient_display_name: str = ""
    patient_age: int = 0
    patient_sex: str = "U"
    patient_mrn: str = ""
