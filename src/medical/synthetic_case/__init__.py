"""Authoritative demo06 synthetic MEDX case — cross-store handoff and unified API flow."""

from src.medical.synthetic_case.constants import (
    DEMO06_CASE_ID,
    DEMO06_PATIENT_ID,
    DEMO06_TENANT_ID,
)
from src.medical.synthetic_case.service import SyntheticCaseService, get_synthetic_case_service

__all__ = [
    "DEMO06_CASE_ID",
    "DEMO06_PATIENT_ID",
    "DEMO06_TENANT_ID",
    "SyntheticCaseService",
    "get_synthetic_case_service",
]