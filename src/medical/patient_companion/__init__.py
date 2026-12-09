"""MEDX patient companion — synthetic two-way follow-up information requests (demo only)."""

from src.medical.patient_companion.service import (
    PatientCompanionService,
    build_patient_companion_service,
    get_patient_companion_service,
)

__all__ = [
    "PatientCompanionService",
    "build_patient_companion_service",
    "get_patient_companion_service",
]