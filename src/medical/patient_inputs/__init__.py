"""MEDX patient_inputs — food, supplements, lifestyle, and PRO capture with provenance (MX-09)."""

from src.medical.patient_inputs.service import PatientInputsService, get_patient_inputs_service

__all__ = ["PatientInputsService", "get_patient_inputs_service"]
