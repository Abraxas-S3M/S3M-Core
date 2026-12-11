"""Pydantic models for SMART on FHIR + CDS Hooks interoperability."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SmartInteropHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="smart_interop")
    draft_notice: str = Field(default="DRAFT — clinician review required")


class SmartLaunchBeginRequest(BaseModel):
    redirect_uri: str = Field(min_length=8, max_length=512)
    launch_mode: str = Field(description="ehr or standalone")
    code_verifier: str = Field(min_length=43, max_length=128)
    iss: str | None = Field(default=None, max_length=256)
    launch: str | None = Field(default=None, max_length=128)


class SmartTokenExchangeRequest(BaseModel):
    code: str = Field(min_length=8, max_length=256)
    code_verifier: str = Field(min_length=43, max_length=128)


class SmartSandboxAuthorizeRequest(BaseModel):
    state: str = Field(min_length=8, max_length=128)
    patient_fhir_id: str = Field(default="Patient/synthetic-smart-01", max_length=128)
    fhir_user: str = Field(default="Practitioner/synthetic-clinician", max_length=128)
