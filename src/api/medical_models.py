"""Pydantic models for MEDX API responses."""

from __future__ import annotations

from typing import Any, Dict, List

from pydantic import BaseModel, Field


class MedxStatusResponse(BaseModel):
    domain: str
    api_enabled: bool
    inference_enabled: bool
    human_review_required: bool
    autonomous_treatment_enabled: bool
    registry: Dict[str, Any]
    adapters: Dict[str, Any]


class Patient360Request(BaseModel):
    seed: int = Field(default=42, ge=0, le=10_000_000)
    role: str = Field(default="medx_demo", max_length=64)


class Patient360Response(BaseModel):
    synthetic_label: str
    seed: int
    patient_id: str
    demographics: Dict[str, Any]
    medical_history: Dict[str, Any]
    patient_timeline: List[Dict[str, Any]]
    laboratory_results: List[Dict[str, Any]]
    medications: List[Dict[str, Any]]
    allergies: List[Dict[str, Any]]
    radiology_summary: Dict[str, Any]
    radiology_reports: List[Dict[str, Any]]
    clinical_evidence: Dict[str, Any]
    fhir_backend: Dict[str, Any]
    integration_snapshot: Dict[str, Any]
    ai_insights: Dict[str, Any]
    provenance: Dict[str, Any]


class PreflightResponse(BaseModel):
    generated_at: str
    stage: str
    ready_for_transfer: bool
    checks: List[Dict[str, Any]]
    models: List[Dict[str, Any]]
    source_repos: List[Dict[str, Any]]


class RegistryResponse(BaseModel):
    models: List[Dict[str, Any]]
    source_adapters: List[Dict[str, Any]]
    inference_any_enabled: bool


class RoleDeniedResponse(BaseModel):
    error: str
    role: str
    allowed_roles: List[str]


class FhirBundleImportRequest(BaseModel):
    envelope: Dict[str, Any] = Field(description="MEDX intake envelope v1 with embedded collection Bundle")