"""FHIR ingestion entry points for MEDX workflow persistence."""

from src.medical.ingestion.pipeline import IngestResult, ingest_fhir_delivery

__all__ = ["IngestResult", "ingest_fhir_delivery"]