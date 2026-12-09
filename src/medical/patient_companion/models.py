"""Request/response models and validation for patient companion contributions."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.medical.patient_companion.constants import (
    COMPATIBLE_HBA1C_UNITS,
    CONTRIBUTION_CORRECTION,
    CONTRIBUTION_HOME_MEASUREMENT,
    CONTRIBUTION_SYMPTOM_DIARY,
    HOME_MEASUREMENT_LOINC_HBA1C,
)


class SymptomDiaryBody(BaseModel):
    symptom_label: str = Field(..., min_length=1, max_length=128)
    severity: int = Field(..., ge=0, le=10)
    notes: str = Field(default="", max_length=4096)


class HomeMeasurementBody(BaseModel):
    loinc_code: str = Field(default=HOME_MEASUREMENT_LOINC_HBA1C, min_length=1, max_length=32)
    value: str = Field(..., min_length=1, max_length=32)
    unit: str = Field(..., min_length=1, max_length=32)
    device_label: str = Field(default="", max_length=256)
    stated_source: str = Field(default="home_glucometer", max_length=128)

    @field_validator("loinc_code")
    @classmethod
    def _supported_loinc(cls, value: str) -> str:
        code = value.strip()
        if code != HOME_MEASUREMENT_LOINC_HBA1C:
            raise ValueError(f"unsupported_loinc:{code}")
        return code

    @field_validator("unit")
    @classmethod
    def _known_unit(cls, value: str) -> str:
        unit = value.strip()
        if unit not in COMPATIBLE_HBA1C_UNITS:
            raise ValueError(f"unsupported_unit:{unit}")
        return unit

    def parsed_value(self) -> Decimal:
        try:
            return Decimal(self.value.strip())
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("invalid_numeric_value") from exc


class CorrectionBody(BaseModel):
    targets_contribution_id: str = Field(..., min_length=1, max_length=64)
    correction_text: str = Field(..., min_length=1, max_length=4096)
    # Optional corrected measurement fields when fixing a home reading.
    corrected_value: Optional[str] = Field(default=None, max_length=32)
    corrected_unit: Optional[str] = Field(default=None, max_length=32)

    @field_validator("corrected_unit")
    @classmethod
    def _corr_unit(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        unit = value.strip()
        if unit and unit not in COMPATIBLE_HBA1C_UNITS:
            raise ValueError(f"unsupported_unit:{unit}")
        return unit or None


class ContributionSubmitRequest(BaseModel):
    """Browser supplies timing and payload only — patient_id is never authoritative."""

    client_request_id: str = Field(..., min_length=8, max_length=128)
    contribution_type: Literal[
        CONTRIBUTION_SYMPTOM_DIARY, CONTRIBUTION_HOME_MEASUREMENT, CONTRIBUTION_CORRECTION
    ]
    occurred_at: str = Field(..., min_length=10, max_length=64)
    stated_source: str = Field(default="patient_portal", max_length=128)
    symptom_diary: Optional[SymptomDiaryBody] = None
    home_measurement: Optional[HomeMeasurementBody] = None
    correction: Optional[CorrectionBody] = None
    patient_id: Optional[str] = Field(default=None, max_length=256)

    def body_for_type(self) -> dict[str, Any]:
        if self.contribution_type == CONTRIBUTION_SYMPTOM_DIARY:
            if self.symptom_diary is None:
                raise ValueError("symptom_diary_required")
            return self.symptom_diary.model_dump()
        if self.contribution_type == CONTRIBUTION_HOME_MEASUREMENT:
            if self.home_measurement is None:
                raise ValueError("home_measurement_required")
            return self.home_measurement.model_dump()
        if self.correction is None:
            raise ValueError("correction_required")
        return self.correction.model_dump()


class ClinicianReviewRequest(BaseModel):
    expected_revision_id: str = Field(..., min_length=1, max_length=64)
    decision: Literal["accepted", "rejected", "discrepancy_noted"]
    reason: str = Field(default="", max_length=2048)
    verify_for_calculation: bool = Field(
        default=False,
        description="When true, marks linked PET observation clinician-verified for baseline math.",
    )