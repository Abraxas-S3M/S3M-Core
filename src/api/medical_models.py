"""Pydantic models for MEDX API responses."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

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


class FollowUpWorkflowActionRequest(BaseModel):
    """Typed clinician follow-up command; action-specific fields carried in the body."""

    action: str = Field(..., max_length=64)
    actor_id: str = Field(default="", max_length=128)
    role: str = Field(default="clinician", max_length=64)
    viewer_id: str = Field(default="", max_length=128)
    obligation_id: str = Field(default="", max_length=128)
    command_key: str = Field(default="", max_length=128)
    expected_revision: int = Field(default=0, ge=0)
    finding_id: str = Field(default="", max_length=128)
    patient_id: str = Field(default="", max_length=128)
    owner_id: str = Field(default="", max_length=128)
    proposed_owner_id: str = Field(default="", max_length=128)
    result_id: str = Field(default="", max_length=128)
    result_version: int = Field(default=0, ge=0)
    review_id: str = Field(default="", max_length=128)
    impact_id: str = Field(default="", max_length=128)
    kind: str = Field(default="", max_length=64)
    finding_revision: int = Field(default=0, ge=0)
    conclusion: str = Field(default="", max_length=2000)
    finding_type: str = Field(default="", max_length=256)
    recommendation: str = Field(default="", max_length=2000)
    summary: str = Field(default="", max_length=4000)
    revision: int = Field(default=1, ge=1)
    status: str = Field(default="", max_length=32)
    overdue_only: bool = False
    prior_conclusion: str = Field(default="", max_length=2000)
    new_conclusion: str = Field(default="", max_length=2000)
    corrected_result_id: str = Field(default="", max_length=128)
    corrected_result_version: int = Field(default=0, ge=0)
    withdrawn: bool = False


class FollowUpInboxResponse(BaseModel):
    items: List[Dict[str, Any]]
    totals: Dict[str, Any]
    viewer_id: str
    role: str


class FollowUpSummaryDraftCreateRequest(BaseModel):
    case_id: str = Field(..., min_length=1, max_length=128)
    obligation_id: str = Field(..., min_length=1, max_length=128)
    destination_id: str = Field(default="site-synthetic-hospital-01", max_length=128)
    workflow_finding_id: Optional[str] = Field(default=None, max_length=128)
    checkpoint_id: Optional[str] = Field(default=None, max_length=128)
    recorded_unresolved_questions: List[str] = Field(default_factory=list)
    refresh_draft_id: Optional[str] = Field(default=None, max_length=128)


class FollowUpSummaryExportApproveRequest(BaseModel):
    draft_version: int = Field(..., ge=1)
    destination_id: str = Field(..., min_length=1, max_length=128)
    case_checkpoint_id: str = Field(..., min_length=1, max_length=128)
    case_id: str = Field(..., min_length=1, max_length=128)


class FollowUpSummaryExportSendRequest(BaseModel):
    draft_version: int = Field(..., ge=1)
    approval_id: str = Field(..., min_length=1, max_length=128)
    client_request_id: str = Field(..., min_length=1, max_length=128)


class CareEpisodeReferralPrepareRequest(BaseModel):
    obligation_id: str = Field(..., min_length=1, max_length=128)
    case_id: str = Field(..., min_length=1, max_length=128)
    case_checkpoint_id: str = Field(..., min_length=1, max_length=128)
    command_key: str = Field(..., min_length=1, max_length=128)


class CareEpisodeReferralCommandRequest(BaseModel):
    expected_revision: int = Field(..., ge=1)
    command_key: str = Field(..., min_length=1, max_length=128)


class CareEpisodeReferralSendRequest(CareEpisodeReferralCommandRequest):
    client_request_id: str = Field(..., min_length=1, max_length=128)
    defer_delivery_ack: bool = False


class CareEpisodeReferralAcceptRequest(CareEpisodeReferralCommandRequest):
    expected_obligation_revision: int = Field(..., ge=1)


class CareEpisodeReferralDeclineRequest(CareEpisodeReferralAcceptRequest):
    reason: str = Field(..., min_length=1, max_length=2048)


class CareEpisodeReferralInfoRequest(CareEpisodeReferralCommandRequest):
    purpose: str = Field(..., min_length=1, max_length=2048)


class PatientCompanionCreateRequest(BaseModel):
    obligation_id: str = Field(..., min_length=1, max_length=128)
    purpose: str = Field(..., min_length=1, max_length=2000)
    patient_visible_wording: str = Field(..., min_length=1, max_length=4000)
    permitted_response_type: str = Field(default="text", max_length=64)
    due_at: str = Field(..., min_length=10, max_length=64)
    clinician_notes: str = Field(default="", max_length=4000)
    command_key: str = Field(..., min_length=1, max_length=128)
    expected_revision: int = Field(..., ge=1)
    preferred_locale: str = Field(default="en", max_length=8)
    locale_wordings: Optional[Dict[str, str]] = None


class PatientCompanionWithdrawRequest(BaseModel):
    command_key: str = Field(..., min_length=1, max_length=128)
    expected_revision: int = Field(..., ge=1)


class PatientCompanionResponseSubmit(BaseModel):
    body: str = Field(..., min_length=1, max_length=8000)
    command_key: str = Field(..., min_length=1, max_length=128)
    patient_id: str = Field(..., min_length=1, max_length=128)
    language: str = Field(default="en", pattern="^(en|ar)$")
    correction_of_response_id: Optional[str] = Field(default=None, max_length=128)


class PatientCompanionReviewRequest(BaseModel):
    review_id: str = Field(..., min_length=1, max_length=128)
    command_key: str = Field(..., min_length=1, max_length=128)
    expected_obligation_revision: int = Field(..., ge=1)
    internal_notes: str = Field(default="", max_length=4000)


class PatientCompanionCloseRequest(BaseModel):
    command_key: str = Field(..., min_length=1, max_length=128)
    expected_obligation_revision: int = Field(..., ge=1)


class PatientCompanionSharingRequest(BaseModel):
    scope: str = Field(..., pattern="^(device|diary)$")
    command_key: str = Field(..., min_length=1, max_length=128)


class PatientCompanionLanguagePreferenceRequest(BaseModel):
    language: str = Field(..., pattern="^(en|ar|english|arabic)$")


class PatientCompanionLocalizedRequestCreate(BaseModel):
    obligation_id: str = Field(..., min_length=1, max_length=128)
    episode_id: str = Field(..., min_length=1, max_length=128)
    template_key: str = Field(..., min_length=1, max_length=256)
    purpose: str = Field(..., min_length=1, max_length=2000)
    permitted_response_type: str = Field(default="text", max_length=64)
    due_at: str = Field(..., min_length=10, max_length=64)
    clinician_notes: str = Field(default="", max_length=4000)
    command_key: str = Field(..., min_length=1, max_length=128)
    expected_revision: int = Field(..., ge=1)
    patient_language: Optional[str] = Field(default=None, max_length=16)


class PatientCompanionOutboundMessageCreate(BaseModel):
    episode_id: str = Field(..., min_length=1, max_length=128)
    template_version_id: str = Field(..., min_length=1, max_length=128)
    information_request_id: Optional[str] = Field(default=None, max_length=128)


class PatientCompanionSimulatedDeliveryRequest(BaseModel):
    delivery_key: str = Field(..., min_length=1, max_length=128)
    language_preference: Optional[str] = Field(default=None, max_length=16)


class PatientCompanionTemplateApproveRequest(BaseModel):
    approving_role: str = Field(..., min_length=1, max_length=128)


class PatientCompanionLocalizedResponseSubmit(BaseModel):
    body: str = Field(..., min_length=1, max_length=8000)
    command_key: str = Field(..., min_length=1, max_length=128)
    patient_id: str = Field(..., min_length=1, max_length=128)
    language: str = Field(default="en", pattern="^(en|ar)$")
    correction_of_response_id: Optional[str] = Field(default=None, max_length=128)
