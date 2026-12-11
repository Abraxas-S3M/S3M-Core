"""Pydantic models for synthetic prior-authorization and payer exchange workflows."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

DRAFT_NOTICE = "DRAFT — clinician review required"


class PayerHealthResponse(BaseModel):
    status: str = Field(default="ok")
    domain: str = Field(default="payer")
    draft_notice: str = Field(default=DRAFT_NOTICE)
    jurisdictions: List[str] = Field(default_factory=lambda: ["US_DaVinci", "KSA_NPHIES"])


class CdsHooksInvokeRequest(BaseModel):
    hook: str = Field(default="order-select")
    hookInstance: str = Field(default="synthetic-hook-instance")
    context: Dict[str, Any] = Field(default_factory=dict)
    draftOrders: List[Dict[str, Any]] = Field(default_factory=list)


class DtrPopulateRequest(BaseModel):
    tenant_id: str
    internal_patient_id: str
    granted_feed_ids: List[str] = Field(default_factory=list)
    service_code: str = Field(default="synthetic-pa-service")


class PasSubmitRequest(BaseModel):
    patient_ref: str = Field(default="Patient/synthetic-verified")
    practitioner_ref: str = Field(default="Practitioner/synthetic-requester")
    service_code: str = Field(default="synthetic-mri-lumbar")
    service_display: str = Field(default="MRI lumbar spine (synthetic indication)")
    questionnaire_response_id: Optional[str] = None


class PasStubRespondRequest(BaseModel):
    claim_id: str
    outcome_note: str = Field(default="Synthetic stub received for documentation")


class NphiesEligibilityRequest(BaseModel):
    patient_ref: str = Field(default="Patient/synthetic-verified")


class NphiesPriorAuthRequest(BaseModel):
    patient_ref: str = Field(default="Patient/synthetic-verified")
    item_code: str = Field(default="synthetic-ortho-procedure")
    item_display: str = Field(default="Orthopedic procedure (synthetic clinical indication)")


class NphiesClaimRequest(BaseModel):
    patient_ref: str = Field(default="Patient/synthetic-verified")
    item_code: str = Field(default="synthetic-professional-visit")


class PacketRecord(BaseModel):
    packet_id: str
    kind: str
    bundle: Dict[str, Any]
    draft_notice: str = Field(default=DRAFT_NOTICE)
