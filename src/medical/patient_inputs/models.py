"""Pydantic models for patient-reported inputs with mandatory provenance (MX-09)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class ProvenanceSource(str, Enum):
    PATIENT = "patient"
    DEVICE = "device"
    APP = "app"


class EntryProvenance(BaseModel):
    """Every patient input carries explicit lineage — unverified until clinician attestation."""

    source: ProvenanceSource
    source_detail: Optional[str] = Field(
        default=None, description="Device label, companion app id, or barcode scanner id"
    )
    measured_at: datetime
    entered_at: datetime
    verified: bool = False


class MealLogRequest(BaseModel):
    patient_id: str
    free_text: Optional[str] = Field(default=None, max_length=4000)
    photo_reference: Optional[str] = Field(default=None, max_length=512)
    barcode: Optional[str] = Field(default=None, max_length=32)
    cultural_food_id: Optional[str] = Field(
        default=None, description="Local fixture id for Gulf/Mediterranean/South Asian foods"
    )
    provenance: EntryProvenance


class SupplementScanRequest(BaseModel):
    patient_id: str
    barcode: Optional[str] = Field(default=None, max_length=32)
    dsld_product_id: Optional[str] = Field(default=None, max_length=64)
    free_text_botanical: Optional[str] = Field(default=None, max_length=2000)
    provenance: EntryProvenance


class LifestyleObservationRequest(BaseModel):
    """Open mHealth / IEEE 1752.1-shaped lifestyle capture (synthetic engineering profile)."""

    patient_id: str
    category: Literal["activity", "sleep", "stress", "substances"]
    schema_type: str = Field(description="e.g. omnh:PhysicalActivity, omnh:SleepDuration")
    payload: Dict[str, Any]
    provenance: EntryProvenance


class ProInstrumentAnswer(BaseModel):
    link_id: str
    value: Any


class ProSubmissionRequest(BaseModel):
    patient_id: str
    instrument_key: Literal["phq9", "gad7", "symptom_diary"]
    questionnaire_version: str = "synthetic-v1"
    answers: List[ProInstrumentAnswer]
    provenance: EntryProvenance

    @field_validator("answers")
    @classmethod
    def require_answers(cls, value: List[ProInstrumentAnswer]) -> List[ProInstrumentAnswer]:
        if not value:
            raise ValueError("answers_required")
        return value


class CareTeamRiskTask(BaseModel):
    task_id: str
    patient_id: str
    instrument_key: str
    reason: str
    positive_items: List[str]
    created_at: str
    draft_notice: str = "DRAFT — clinician review required"


class PatientInputRecord(BaseModel):
    entry_id: str
    tenant_id: str
    patient_id: str
    input_type: Literal["meal", "supplement", "lifestyle", "pro"]
    provenance: EntryProvenance
    body: Dict[str, Any]
    created_at: str


class ClinicianPatientInputsBundle(BaseModel):
    patient_id: str
    patient_reported: List[PatientInputRecord]
    verified_clinical_stub: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Placeholder until MX-14 clinical verification bridge lands",
    )
    draft_notice: str = "DRAFT — clinician review required"
