"""Unified clinical terminology — MeSH, ICD-11, LOINC, UMLS, HPO, RxNorm (MX-48)."""

from src.medical.terminology.service import TerminologyService, get_terminology_service

__all__ = ["TerminologyService", "get_terminology_service"]
