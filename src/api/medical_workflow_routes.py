"""MEDX workflow routes — principals, demo fixtures, change brief, and checkpoint API."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.api.medical_findings_routes import findings_router
from src.api.medical_models import (
    CareEpisodeReferralAcceptRequest,
    CareEpisodeReferralCommandRequest,
    CareEpisodeReferralDeclineRequest,
    CareEpisodeReferralInfoRequest,
    CareEpisodeReferralPrepareRequest,
    CareEpisodeReferralSendRequest,
    FollowUpInboxResponse,
    FollowUpSummaryDraftCreateRequest,
    FollowUpSummaryExportApproveRequest,
    FollowUpSummaryExportSendRequest,
    FollowUpWorkflowActionRequest,
    PatientCompanionCloseRequest,
    PatientCompanionCreateRequest,
    PatientCompanionLocalizedRequestCreate,
    PatientCompanionResponseSubmit,
    PatientCompanionReviewRequest,
    PatientCompanionSharingRequest,
    PatientCompanionWithdrawRequest,
)
from src.api.medical_workflow_demo_routes import ClinicianReviewRequest
from src.api.medical_patient_companion_routes import patient_companion_router
from src.api.medical_identity_routes import identity_router
from src.api.medical_pilot_routes import pilot_router
from src.api.medical_silent_pilot_routes import silent_pilot_router
from src.api.medical_imaging_operational_routes import operational_router
from src.api.medical_imaging_interop_routes import imaging_interop_router
from src.api.medical_synthetic_case_routes import synthetic_case_router
from src.api.medical_care_episode_routes import care_episode_router
from src.api.medical_rpm_routes import rpm_router
from src.api.medical_telehealth_routes import router as telehealth_router
from src.medical.follow_up.service import get_follow_up_inbox_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.follow_up_export.contract import receiver_contract_record
from src.medical.follow_up_export.destination import get_destination
from src.medical.follow_up_export.errors import (
    ApprovalInvalidError,
    ApprovalStaleError,
    DeliveryNotFoundError,
    DraftNotFoundError,
    FollowUpExportError,
    UnauthorizedExportError,
)
from src.medical.follow_up_export.service import get_follow_up_summary_export_service
from src.medical.care_episode.referral.errors import (
    ReferralConcurrentDecisionError,
    ReferralError,
    ReferralIdempotencyConflictError,
    ReferralNotFoundError,
    ReferralScopeError,
    ReferralStaleSummaryError,
    ReferralStateError,
)
from src.medical.care_episode.referral.service import get_care_episode_referral_service
from src.medical.workflow.access import (
    dispatch_follow_up_action,
    follow_up_inbox_for_principal,
    follow_up_obligation_for_principal,
    list_notifications_for_principal,
    reject_impersonation,
    require_patient,
    require_source,
)
from src.medical.persistence.store import get_medx_store
from src.medical.genomic.authz import GENOMIC_REVIEW_PURPOSE
from src.medical.genomic.service import get_genomic_evidence_service
from src.medical.pet.personal_baseline_service import get_personal_baseline_service
from src.medical.workflow.change_brief_service import get_medx_change_brief_service
from src.medical.workflow.review_factory import get_workflow_specialist_review_service
from src.medical.workflow.specialist_review_service import refresh_proposal_comparisons
from src.medical.workflow.checkpoint_service import (
    assign_task_owner,
    close_task,
    findings_brief,
    historical_replay,
    ingest_fhir_for_principal,
    record_task_review,
    reopen_task_after_invalidated_closure,
    issue_producer_evidence_snapshot,
    run_deterministic_producer_fixture,
    submit_producer_contract,
)
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.comparator import SourceLifecycle
from src.medical.workflow.dependencies import (
    get_medx_workflow_fixture_principal,
    get_medx_workflow_principal,
)
from src.medical.workflow.handoff import (
    ACCEPT_SOURCE_REVISION_ROUTE,
    MARK_BRIEF_READ_ROUTE,
    PATIENT_CHANGES_ROUTE,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.handoff.arbitration_service import (
    get_evidence_arbitration_service,
    validated_output_from_dict,
)
from src.medical.handoff.radiology_arbitration_fixture import (
    CHECKPOINT,
    SYNTHETIC_BATCH_ID,
    SYNTHETIC_PATIENT,
    build_synthetic_radiology_amendment_batch,
)
from src.medical.task_router.execution import get_model_execution_gate
from src.medical.task_router.models import default_policy_version
from src.medical.task_router.service import route_specialist_task
from src.medical.workflow.service import (
    build_authorized_patient_360,
    import_gate_stub,
    review_queue_stub,
    workflow_status_payload,
)

workflow_router = APIRouter(prefix="/workflow", tags=["MEDX Workflow"])
workflow_router.include_router(findings_router)
workflow_router.include_router(synthetic_case_router)
workflow_router.include_router(care_episode_router)
workflow_router.include_router(patient_companion_router)
workflow_router.include_router(pilot_router)
workflow_router.include_router(silent_pilot_router)
workflow_router.include_router(operational_router)
workflow_router.include_router(imaging_interop_router)
workflow_router.include_router(identity_router)
workflow_router.include_router(rpm_router)
workflow_router.include_router(telehealth_router)


def _follow_up_router() -> FollowUpWorkflowRouter:
    return FollowUpWorkflowRouter(get_follow_up_inbox_service())


class FhirIngestRequest(BaseModel):
    source_id: str = Field(..., min_length=1, max_length=128)
    delivery_id: str = Field(..., min_length=1, max_length=128)
    opaque_revision: str = Field(..., min_length=1, max_length=256)
    bundle: Dict[str, Any]
    revision_seq: Optional[int] = Field(default=None, ge=0)
    learned_at: Optional[str] = Field(default=None, max_length=64)
    reference_map_resolved: bool = True
    source_accessible: bool = True


class TaskCloseRequest(BaseModel):
    closure_revision_key: str = Field(..., min_length=8, max_length=128)


class TaskReopenRequest(BaseModel):
    reason: str = Field(default="closure_evidence_invalidated", max_length=512)


class ProducerSubmitRequest(BaseModel):
    contract: Dict[str, Any]


class SpecialistRouteRequest(BaseModel):
    task_id: str = Field(..., min_length=1, max_length=128)
    purpose: str = Field(..., min_length=1, max_length=128)
    authorized_snapshot_id: str = Field(..., min_length=1, max_length=256)
    patient_id: str = Field(..., min_length=1, max_length=256)
    available_modalities: list[str] = Field(..., min_length=1)
    policy_version: str = Field(default_factory=default_policy_version, max_length=64)
    task_params: Dict[str, Any] = Field(default_factory=dict)
    preferred_producer_id: str | None = Field(default=None, max_length=256)
    force_primary_timeout: bool = False


class ProducerSnapshotIssueRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    bounded_task: str = Field(..., min_length=1, max_length=256)
    purpose: str = Field(..., min_length=1, max_length=256)
    committed_revision_key: str = Field(..., min_length=8, max_length=128)


class EvidenceArbitrationBatchRequest(BaseModel):
    batch_id: str = Field(..., min_length=8, max_length=128)
    checkpoint: str = Field(..., min_length=4, max_length=128)
    outputs: list[Dict[str, Any]]
    snapshot_revision_keys: list[str] = Field(default_factory=list)
    task_required_subjects: list[str] = Field(default_factory=list)


class WorkflowPatient360Request(BaseModel):
    seed: int = Field(default=42, ge=0, le=10_000_000)
    role: Optional[str] = Field(default=None, max_length=64)
    tenant_id: Optional[str] = Field(default=None, max_length=128)
    patient_id: Optional[str] = Field(default=None, max_length=128)


class AcceptSourceRevisionBody(BaseModel):
    fields: Dict[str, str] = Field(..., description="Radiology report sections keyed by field path")
    lifecycle: SourceLifecycle = SourceLifecycle.ACTIVE
    predecessor_revision_id: Optional[str] = None
    amendment_id: Optional[str] = None
    defer_impacts: bool = False


class ReadCheckpointBody(BaseModel):
    reviewer_id: str
    event_seq: int = Field(..., ge=0)


class GenomicFixtureIntakeBody(BaseModel):
    fixture: Dict[str, Any]
    purpose: str = Field(default=GENOMIC_REVIEW_PURPOSE, max_length=128)


class GenomicClinicianReviewBody(BaseModel):
    summary: str = Field(..., min_length=1, max_length=4000)
    citations: list[Dict[str, Any]] = Field(default_factory=list)
@workflow_router.get("/status")
async def medx_workflow_status(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return workflow_status_payload(principal=principal)


@workflow_router.post("/patient360")
async def medx_workflow_patient_360(
    req: WorkflowPatient360Request,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return build_authorized_patient_360(principal=principal, seed=req.seed)


@workflow_router.get("/review/queue")
async def medx_workflow_review_queue(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return review_queue_stub(principal=principal)


@workflow_router.post("/import/gate")
async def medx_workflow_import_gate(
    source_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return import_gate_stub(principal=principal, source_id=source_id)


@workflow_router.get("/patients/{patient_id}/personal-baseline")
async def patient_personal_baseline(
    patient_id: str,
    measurement_code: str = Query(default="4548-4", max_length=32),
    checkpoint_at: Optional[str] = Query(default=None),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    ckpt = checkpoint_at
    if not ckpt:
        from datetime import datetime, timezone

        ckpt = datetime.now(timezone.utc).isoformat()
    try:
        return get_personal_baseline_service().compute_and_persist(
            principal=principal,
            patient_id=patient_id,
            measurement_code=measurement_code,
            checkpoint_at=ckpt,
            change_trigger="api_request",
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@workflow_router.get("/patients/{patient_id}/personal-baseline/replay/{content_hash}")
async def replay_personal_baseline(
    patient_id: str,
    content_hash: str,
    measurement_code: str = Query(default="4548-4", max_length=32),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    stored = get_personal_baseline_service().replay_snapshot(
        principal=principal,
        patient_id=patient_id,
        content_hash=content_hash,
        measurement_code=measurement_code,
    )
    if stored is None:
        raise HTTPException(status_code=404, detail="baseline_snapshot_not_found")
    return stored


@workflow_router.get("/patients/{patient_id}/genomic/timeline")
async def patient_genomic_timeline(
    patient_id: str,
    purpose: str = Query(default=GENOMIC_REVIEW_PURPOSE, max_length=128),
    learned_before: Optional[str] = Query(default=None, max_length=64),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    svc = get_genomic_evidence_service()
    try:
        entries = svc.timeline(
            principal, patient_id, purpose=purpose, learned_before=learned_before
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"patient_id": patient_id, "purpose": purpose, "entries": entries}


@workflow_router.get("/patients/{patient_id}/genomic/reports/{revision_id}")
async def patient_genomic_report_card(
    patient_id: str,
    revision_id: str,
    purpose: str = Query(default=GENOMIC_REVIEW_PURPOSE, max_length=128),
    as_of_learned_at: Optional[str] = Query(default=None, max_length=64),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    svc = get_genomic_evidence_service()
    try:
        card = svc.report_card(
            principal,
            revision_id=revision_id,
            purpose=purpose,
            as_of_learned_at=as_of_learned_at,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if card.get("patient_id") != patient_id:
        raise HTTPException(status_code=404, detail="report_revision_not_found")
    return card


@workflow_router.get("/patients/{patient_id}/genomic/audit-summary")
async def patient_genomic_audit_summary(
    patient_id: str,
    purpose: str = Query(default=GENOMIC_REVIEW_PURPOSE, max_length=128),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    return get_genomic_evidence_service().audit_summary(principal, patient_id, purpose=purpose)


@workflow_router.get("/patients/{patient_id}/genomic/export")
async def patient_genomic_export(
    patient_id: str,
    purpose: str = Query(default=GENOMIC_REVIEW_PURPOSE, max_length=128),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    return get_genomic_evidence_service().export_bundle(principal, patient_id, purpose=purpose)


@workflow_router.post("/patients/{patient_id}/genomic/intake")
async def patient_genomic_intake(
    patient_id: str,
    body: GenomicFixtureIntakeBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    doc = dict(body.fixture)
    if str(doc.get("patient_id", patient_id)).strip() != patient_id:
        raise HTTPException(status_code=400, detail="wrong_patient_binding")
    svc = get_genomic_evidence_service()
    try:
        return svc.intake_fixture_document(principal, doc, purpose=body.purpose)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@workflow_router.post("/patients/{patient_id}/genomic/reports/{revision_id}/clinician-review")
async def patient_genomic_clinician_review(
    patient_id: str,
    revision_id: str,
    body: GenomicClinicianReviewBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    svc = get_genomic_evidence_service()
    try:
        return svc.record_clinician_review(
            principal, revision_id=revision_id, summary=body.summary, citations=body.citations
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@workflow_router.post("/demo/patients/{patient_id}/genomic/seed-catalog")
async def demo_genomic_seed_catalog(
    patient_id: str,
    purpose: str = Query(default=GENOMIC_REVIEW_PURPOSE, max_length=128),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    results = get_genomic_evidence_service().seed_catalog(principal, purpose=purpose)
    return {"patient_id": patient_id, "intake_results": results}


@workflow_router.get("/patients/{patient_id}/observations/{revision_id}")
async def patient_observation_evidence(
    patient_id: str,
    revision_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    require_patient(principal, patient_id)
    evidence = get_personal_baseline_service().evidence_for_revision(
        principal=principal, patient_id=patient_id, revision_id=revision_id
    )
    if evidence is None:
        raise HTTPException(status_code=404, detail="observation_revision_not_found")
    if evidence.get("access") == "denied":
        raise HTTPException(status_code=403, detail=evidence.get("reason", "source_grant_denied"))
    return evidence


@workflow_router.get("/patients/{patient_id}/changes")
async def patient_change_brief(
    patient_id: str,
    reviewer_id: Optional[str] = Query(default=None),
    after_event_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    include_restricted: bool = Query(default=False),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ = PATIENT_CHANGES_ROUTE
    require_patient(principal, patient_id)
    reject_impersonation(principal, reviewer_id)
    rid = principal.actor_id
    return get_medx_change_brief_service().patient_change_brief(
        patient_id=patient_id,
        reviewer_id=rid,
        after_event_seq=after_event_seq,
        limit=limit,
        include_restricted=include_restricted,
    )


@workflow_router.post("/patients/{patient_id}/sources/{source_id}/revisions")
async def accept_source_revision(
    patient_id: str,
    source_id: str,
    body: AcceptSourceRevisionBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ = ACCEPT_SOURCE_REVISION_ROUTE
    require_patient(principal, patient_id)
    require_source(principal, source_id)
    try:
        return get_medx_change_brief_service().accept_source_revision(
            patient_id=patient_id,
            source_id=source_id,
            fields=body.fields,
            lifecycle=body.lifecycle,
            predecessor_revision_id=body.predecessor_revision_id,
            amendment_id=body.amendment_id,
            defer_impacts=body.defer_impacts,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@workflow_router.post("/patients/{patient_id}/changes/read_checkpoint")
async def mark_brief_read(
    patient_id: str,
    body: ReadCheckpointBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ = MARK_BRIEF_READ_ROUTE
    require_patient(principal, patient_id)
    reject_impersonation(principal, body.reviewer_id)
    return get_medx_change_brief_service().mark_brief_read(
        patient_id=patient_id,
        reviewer_id=principal.actor_id,
        event_seq=body.event_seq,
    )


@workflow_router.post("/internal/process_pending_impacts/{amendment_id}")
async def process_pending_impacts(
    amendment_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    try:
        return get_medx_change_brief_service().process_pending_impact_job(amendment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@workflow_router.get("/route-decisions/{route_decision_id}")
async def workflow_route_decision(
    route_decision_id: str,
    include_restricted: bool = Query(default=False),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return get_workflow_specialist_review_service().route_decision_view(
        principal=principal,
        route_decision_id=route_decision_id,
        include_restricted=include_restricted,
    )


@workflow_router.post("/route-decisions/{route_decision_id}/refresh-comparison")
async def workflow_refresh_route_comparison(
    route_decision_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_workflow_specialist_review_service()
    return refresh_proposal_comparisons(svc, route_decision_id)


@workflow_router.post("/route-decisions/{route_decision_id}/review")
async def workflow_submit_review(
    route_decision_id: str,
    body: ClinicianReviewRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_workflow_specialist_review_service()
    follow_up = None
    if body.propose_follow_up:
        follow_up = {
            "propose_follow_up": True,
            "reason": body.follow_up_reason,
            "owner_actor_id": body.follow_up_owner_actor_id,
        }
    return svc.submit_review_command(
        principal=principal,
        route_decision_id=route_decision_id,
        action=body.action,
        expected_candidate_id=body.expected_candidate_id,
        expected_candidate_revision=body.expected_candidate_revision,
        expected_evidence_revision_id=body.expected_evidence_revision_id,
        corrected_summary=body.corrected_summary,
        dismiss_reason=body.dismiss_reason,
        idempotency_key=body.idempotency_key,
        follow_up=follow_up,
        include_restricted=False,
    )


@workflow_router.post("/ingest/fhir")
async def medx_workflow_ingest_fhir(
    req: FhirIngestRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    store = get_medx_store()
    return ingest_fhir_for_principal(
        principal=principal,
        store=store,
        source_id=req.source_id,
        delivery_id=req.delivery_id,
        opaque_revision=req.opaque_revision,
        bundle=req.bundle,
        revision_seq=req.revision_seq,
        learned_at=req.learned_at,
        reference_map_resolved=req.reference_map_resolved,
        source_accessible=req.source_accessible,
    )


@workflow_router.get("/brief")
async def medx_workflow_brief(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return findings_brief(principal=principal, store=get_medx_store())


@workflow_router.get("/history/replay")
async def medx_workflow_history_replay(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return historical_replay(principal=principal, store=get_medx_store())


@workflow_router.post("/tasks/{task_id}/assign")
async def medx_workflow_task_assign(
    task_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return assign_task_owner(principal=principal, store=get_medx_store(), task_id=task_id)


@workflow_router.post("/tasks/{task_id}/review")
async def medx_workflow_task_review(
    task_id: str,
    verdict: str = "acknowledged",
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return record_task_review(
        principal=principal, store=get_medx_store(), task_id=task_id, verdict=verdict
    )


@workflow_router.post("/tasks/{task_id}/close")
async def medx_workflow_task_close(
    task_id: str,
    req: TaskCloseRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return close_task(
        principal=principal,
        store=get_medx_store(),
        task_id=task_id,
        closure_revision_key=req.closure_revision_key,
    )


@workflow_router.post("/tasks/{task_id}/reopen")
async def medx_workflow_task_reopen(
    task_id: str,
    req: TaskReopenRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return reopen_task_after_invalidated_closure(
        principal=principal,
        store=get_medx_store(),
        task_id=task_id,
        reason=req.reason,
    )


@workflow_router.post("/producer/evidence-snapshot")
async def medx_workflow_producer_snapshot(
    req: ProducerSnapshotIssueRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return issue_producer_evidence_snapshot(
        principal=principal,
        store=get_medx_store(),
        patient_id=req.patient_id,
        bounded_task=req.bounded_task,
        purpose=req.purpose,
        committed_revision_key=req.committed_revision_key,
    )


@workflow_router.post("/producer/submit")
async def medx_workflow_producer_submit(
    req: ProducerSubmitRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return submit_producer_contract(
        principal=principal, store=get_medx_store(), contract_body=req.contract
    )


@workflow_router.post("/specialist/route")
async def medx_specialist_route(
    req: SpecialistRouteRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    require_patient(principal, req.patient_id)
    return route_specialist_task(
        principal=principal,
        task_id=req.task_id,
        purpose=req.purpose,
        authorized_snapshot_id=req.authorized_snapshot_id,
        patient_id=req.patient_id,
        available_modalities=req.available_modalities,
        task_params=req.task_params,
        preferred_producer_id=req.preferred_producer_id,
        store=get_medx_store(),
        force_primary_timeout=req.force_primary_timeout,
    )


@workflow_router.get("/specialist/runs/{run_id}")
async def medx_specialist_run_audit(
    run_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    from src.medical.task_router.router import MedxTaskRouter

    audit = MedxTaskRouter(store=get_medx_store()).get_run_audit(run_id=run_id)
    if audit is None:
        raise HTTPException(status_code=404, detail="run not found")
    if audit["run"]["tenant_id"] != principal.tenant_id:
        raise HTTPException(status_code=403, detail="Tenant mismatch")
    patient_id = str(audit["run"].get("patient_id") or "")
    if patient_id:
        require_patient(principal, patient_id)
    audit["model_execution_calls"] = get_model_execution_gate().call_count
    return audit


@workflow_router.post("/patients/{patient_id}/evidence-arbitration/batches")
async def medx_register_evidence_arbitration_batch(
    patient_id: str,
    req: EvidenceArbitrationBatchRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    require_patient(principal, patient_id)
    outputs = [validated_output_from_dict(o) for o in req.outputs]
    try:
        return get_evidence_arbitration_service().register_batch(
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            batch_id=req.batch_id,
            checkpoint=req.checkpoint,
            outputs=outputs,
            snapshot_revision_keys=req.snapshot_revision_keys,
            task_required_subjects=req.task_required_subjects,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@workflow_router.post("/patients/{patient_id}/evidence-arbitration/batches/{batch_id}/run")
async def medx_run_evidence_arbitration(
    patient_id: str,
    batch_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    require_patient(principal, patient_id)
    try:
        return get_evidence_arbitration_service().run_arbitration(
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            batch_id=batch_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@workflow_router.get("/patients/{patient_id}/evidence-arbitration/drafts")
async def medx_list_evidence_arbitration_drafts(
    patient_id: str,
    batch_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return get_evidence_arbitration_service().list_draft_comparisons(
        principal=principal, patient_id=patient_id, batch_id=batch_id
    )


@workflow_router.get("/evidence-arbitration/comparisons/{comparison_id}")
async def medx_get_evidence_arbitration_comparison(
    comparison_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return get_evidence_arbitration_service().get_comparison_for_review(
        principal=principal, comparison_id=comparison_id
    )


@workflow_router.post("/evidence-arbitration/comparisons/{comparison_id}/authorize")
async def medx_authorize_evidence_arbitration(
    comparison_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return get_evidence_arbitration_service().authorize_comparison(
        principal=principal, comparison_id=comparison_id
    )


@workflow_router.post("/evidence-arbitration/synthetic-radiology-fixture")
async def medx_synthetic_radiology_arbitration_fixture(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    outputs, snapshot_keys, task_subjects = build_synthetic_radiology_amendment_batch(
        tenant_id=principal.tenant_id
    )
    require_patient(principal, SYNTHETIC_PATIENT)
    svc = get_evidence_arbitration_service()
    reg = svc.register_batch(
        tenant_id=principal.tenant_id,
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
        checkpoint=CHECKPOINT,
        outputs=[validated_output_from_dict(o) for o in outputs],
        snapshot_revision_keys=snapshot_keys,
        task_required_subjects=task_subjects,
    )
    run = svc.run_arbitration(
        tenant_id=principal.tenant_id,
        patient_id=SYNTHETIC_PATIENT,
        batch_id=SYNTHETIC_BATCH_ID,
    )
    return {"registration": reg, "arbitration_run": run, "synthetic_label": "SYNTHETIC_RADIOLOGY_ARBITRATION"}


@workflow_router.get("/follow-up/team-inbox")
async def medx_follow_up_team_inbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.follow_up.team_inbox.service import get_follow_up_team_inbox_service
    from src.medical.workflow.team_inbox_access import team_inbox_for_principal

    return team_inbox_for_principal(principal=principal, service=get_follow_up_team_inbox_service())


@workflow_router.post("/follow-up/team-inbox/process-escalations")
async def medx_follow_up_team_inbox_process_escalations(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
    worker_id: str | None = None,
) -> Dict[str, Any]:
    from src.medical.follow_up.team_inbox.service import get_follow_up_team_inbox_service
    from src.medical.workflow.team_inbox_access import process_team_escalations_for_worker

    return process_team_escalations_for_worker(
        principal=principal,
        service=get_follow_up_team_inbox_service(),
        worker_id=worker_id,
    )


@workflow_router.get("/follow-up/inbox", response_model=FollowUpInboxResponse)
async def medx_follow_up_inbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
    role: str = "clinician",
    status: str | None = None,
    patient_id: str | None = None,
    overdue_only: bool = False,
    viewer_id: str | None = None,
) -> Dict[str, Any]:
    return follow_up_inbox_for_principal(
        principal=principal,
        router=_follow_up_router(),
        role=role,
        status=status,
        patient_id=patient_id,
        overdue_only=overdue_only,
        viewer_id=viewer_id,
    )


@workflow_router.get("/follow-up/obligations/{obligation_id}")
async def medx_follow_up_obligation(
    obligation_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return follow_up_obligation_for_principal(
        principal=principal,
        service=get_follow_up_inbox_service(),
        obligation_id=obligation_id,
    )


@workflow_router.post("/follow-up/actions")
async def medx_follow_up_action(
    req: FollowUpWorkflowActionRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return dispatch_follow_up_action(
        principal=principal,
        router=_follow_up_router(),
        service=get_follow_up_inbox_service(),
        payload=req.model_dump(exclude_none=True),
    )


@workflow_router.get("/follow-up/notifications/{recipient_id}")
async def medx_follow_up_notifications(
    recipient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return list_notifications_for_principal(
        principal=principal,
        service=get_follow_up_inbox_service(),
        recipient_id=recipient_id,
    )


def _export_http_error(exc: FollowUpExportError) -> HTTPException:
    if isinstance(exc, (DraftNotFoundError, DeliveryNotFoundError)):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ApprovalStaleError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, UnauthorizedExportError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ApprovalInvalidError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


@workflow_router.get("/follow-up/summary-export/contract")
async def medx_follow_up_summary_export_contract(
    destination_id: str = "site-synthetic-hospital-01",
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.workflow.capabilities import MedxCapability

    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    dest = get_destination(destination_id)
    return receiver_contract_record(dest)


@workflow_router.post("/follow-up/summary-export/drafts")
async def medx_follow_up_summary_export_create_draft(
    req: FollowUpSummaryDraftCreateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_follow_up_summary_export_service()
    try:
        return svc.create_draft(
            principal,
            case_id=req.case_id,
            obligation_id=req.obligation_id,
            destination_id=req.destination_id,
            workflow_finding_id=req.workflow_finding_id,
            checkpoint_id=req.checkpoint_id,
            recorded_unresolved_questions=req.recorded_unresolved_questions,
            refresh_draft_id=req.refresh_draft_id,
        )
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.get("/follow-up/summary-export/drafts/{draft_id}/preview")
async def medx_follow_up_summary_export_preview(
    draft_id: str,
    draft_version: int | None = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_follow_up_summary_export_service()
    try:
        return svc.preview_for_clinician(principal, draft_id=draft_id, version=draft_version)
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.post("/follow-up/summary-export/drafts/{draft_id}/approve")
async def medx_follow_up_summary_export_approve(
    draft_id: str,
    req: FollowUpSummaryExportApproveRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_follow_up_summary_export_service()
    try:
        return svc.approve_draft(
            principal,
            draft_id=draft_id,
            draft_version=req.draft_version,
            destination_id=req.destination_id,
            case_checkpoint_id=req.case_checkpoint_id,
            case_id=req.case_id,
        )
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.post("/follow-up/summary-export/drafts/{draft_id}/send")
async def medx_follow_up_summary_export_send(
    draft_id: str,
    req: FollowUpSummaryExportSendRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_follow_up_summary_export_service()
    try:
        return svc.send_approved_summary(
            principal,
            draft_id=draft_id,
            draft_version=req.draft_version,
            approval_id=req.approval_id,
            client_request_id=req.client_request_id,
        )
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.post("/follow-up/summary-export/deliveries/{delivery_id}/reconcile")
async def medx_follow_up_summary_export_reconcile(
    delivery_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_follow_up_summary_export_service()
    try:
        return svc.reconcile_delivery(principal, delivery_id=delivery_id)
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.get("/follow-up/summary-export/deliveries/{delivery_id}")
async def medx_follow_up_summary_export_delivery(
    delivery_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_follow_up_summary_export_service()
    try:
        return svc.get_delivery(principal, delivery_id=delivery_id)
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


def _referral_http_error(exc: ReferralError) -> HTTPException:
    if isinstance(exc, ReferralNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (ReferralStaleSummaryError, ReferralConcurrentDecisionError)):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ReferralScopeError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ReferralIdempotencyConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ReferralStateError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


@workflow_router.post("/care-episode/referral/prepare")
async def medx_care_episode_referral_prepare(
    req: CareEpisodeReferralPrepareRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.prepare_referral(
            principal,
            obligation_id=req.obligation_id,
            case_id=req.case_id,
            case_checkpoint_id=req.case_checkpoint_id,
            command_key=req.command_key,
        )
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.post("/care-episode/referral/{referral_id}/approve")
async def medx_care_episode_referral_approve(
    referral_id: str,
    req: CareEpisodeReferralCommandRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.approve_referral(
            principal,
            referral_id=referral_id,
            expected_revision=req.expected_revision,
            command_key=req.command_key,
        )
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.post("/care-episode/referral/{referral_id}/send")
async def medx_care_episode_referral_send(
    referral_id: str,
    req: CareEpisodeReferralSendRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.send_referral(
            principal,
            referral_id=referral_id,
            expected_revision=req.expected_revision,
            client_request_id=req.client_request_id,
            command_key=req.command_key,
            defer_delivery_ack=req.defer_delivery_ack,
        )
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.post("/care-episode/referral/{referral_id}/delivery-ack")
async def medx_care_episode_referral_delivery_ack(
    referral_id: str,
    req: CareEpisodeReferralCommandRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.acknowledge_delivery(
            principal,
            referral_id=referral_id,
            expected_revision=req.expected_revision,
            command_key=req.command_key,
        )
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc


@workflow_router.post("/care-episode/referral/{referral_id}/accept")
async def medx_care_episode_referral_accept(
    referral_id: str,
    req: CareEpisodeReferralAcceptRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.accept_referral(
            principal,
            referral_id=referral_id,
            expected_revision=req.expected_revision,
            expected_obligation_revision=req.expected_obligation_revision,
            command_key=req.command_key,
        )
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc


@workflow_router.post("/care-episode/referral/{referral_id}/decline")
async def medx_care_episode_referral_decline(
    referral_id: str,
    req: CareEpisodeReferralDeclineRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.decline_referral(
            principal,
            referral_id=referral_id,
            expected_revision=req.expected_revision,
            expected_obligation_revision=req.expected_obligation_revision,
            reason=req.reason,
            command_key=req.command_key,
        )
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc


@workflow_router.get("/care-episode/referral/{referral_id}/preview")
async def medx_care_episode_referral_preview(
    referral_id: str,
    audience: str = Query(default="receiving", pattern="^(sending|receiving)$"),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.preview(principal, referral_id=referral_id, audience=audience)
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc
    except FollowUpExportError as exc:
        raise _export_http_error(exc) from exc


@workflow_router.get("/care-episode/referral/{referral_id}/timeline")
async def medx_care_episode_referral_timeline(
    referral_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_care_episode_referral_service()
    try:
        return svc.checkpoint_timeline(referral_id)
    except ReferralError as exc:
        raise _referral_http_error(exc) from exc


@workflow_router.get("/patient-companion/follow-up/home")
async def medx_patient_companion_home(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import assert_patient_actor, require_clinician_review
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service
    from src.medical.workflow.access import require_patient
    from src.medical.workflow.capabilities import MedxCapability

    if principal.has_capability(MedxCapability.PATIENT_RESPOND):
        assert_patient_actor(principal, patient_id)
    else:
        require_clinician_review(principal)
        require_patient(principal, patient_id)
    return get_follow_up_exchange_service().patient_home(patient_id)


@workflow_router.get("/patient-companion/follow-up/obligations/{obligation_id}/requests")
async def medx_patient_companion_clinician_bundle(
    obligation_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import require_clinician_review
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service
    from src.medical.workflow.access import require_patient

    require_clinician_review(principal)
    bundle = get_follow_up_exchange_service().clinician_bundle_for_obligation(obligation_id)
    require_patient(principal, str(bundle["obligation"].get("patient_id") or ""))
    return bundle


@workflow_router.post("/patient-companion/follow-up/requests")
async def medx_patient_companion_create_request(
    req: PatientCompanionCreateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import require_clinician_review
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service
    from src.medical.workflow.access import require_patient

    require_clinician_review(principal)
    svc = get_follow_up_exchange_service()
    ob = svc._follow_up.get_obligation(req.obligation_id)
    require_patient(principal, str(ob.get("patient_id") or ""))
    return svc.create_information_request(
        obligation_id=req.obligation_id,
        issuing_actor_id=principal.actor_id,
        purpose=req.purpose,
        patient_visible_wording=req.patient_visible_wording,
        permitted_response_type=req.permitted_response_type,
        due_at=req.due_at,
        clinician_notes=req.clinician_notes,
        command_key=req.command_key,
        expected_revision=req.expected_revision,
        locale_wordings=req.locale_wordings,
        preferred_locale=req.preferred_locale,
    )


@workflow_router.post("/patient-companion/follow-up/requests/localized")
async def medx_patient_companion_create_localized_request(
    req: PatientCompanionLocalizedRequestCreate,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import require_clinician_review
    from src.medical.patient_companion.messaging_service import get_patient_messaging_service
    from src.medical.workflow.access import require_patient

    require_clinician_review(principal)
    svc = get_patient_messaging_service()
    ob = svc._exchange._follow_up.get_obligation(req.obligation_id)
    require_patient(principal, str(ob.get("patient_id") or ""))
    return svc.issue_localized_information_request(
        obligation_id=req.obligation_id,
        issuing_actor_id=principal.actor_id,
        template_key=req.template_key,
        purpose=req.purpose,
        permitted_response_type=req.permitted_response_type,
        due_at=req.due_at,
        clinician_notes=req.clinician_notes,
        command_key=req.command_key,
        expected_revision=req.expected_revision,
        episode_id=req.episode_id,
        patient_language=req.patient_language,
    )


@workflow_router.post("/patient-companion/follow-up/requests/{request_id}/withdraw")
async def medx_patient_companion_withdraw(
    request_id: str,
    req: PatientCompanionWithdrawRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import require_clinician_review
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service
    from src.medical.workflow.access import require_patient

    require_clinician_review(principal)
    svc = get_follow_up_exchange_service()
    stored = svc._repo.get_request(request_id)
    if stored:
        require_patient(principal, stored.patient_id)
    return svc.withdraw_information_request(
        request_id=request_id,
        actor_id=principal.actor_id,
        command_key=req.command_key,
        expected_revision=req.expected_revision,
    )


@workflow_router.post("/patient-companion/follow-up/requests/{request_id}/responses")
async def medx_patient_companion_submit_response(
    request_id: str,
    req: PatientCompanionResponseSubmit,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import assert_patient_actor
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service

    assert_patient_actor(principal, req.patient_id)
    return get_follow_up_exchange_service().submit_patient_response(
        request_id=request_id,
        patient_actor_id=principal.actor_id,
        patient_id=req.patient_id,
        body=req.body,
        command_key=req.command_key,
        correction_of_response_id=req.correction_of_response_id,
        language=req.language,
    )


@workflow_router.post("/patient-companion/follow-up/responses/{response_id}/review")
async def medx_patient_companion_review_response(
    response_id: str,
    req: PatientCompanionReviewRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import require_clinician_review
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service
    from src.medical.workflow.access import require_patient

    require_clinician_review(principal)
    svc = get_follow_up_exchange_service()
    resp = svc._repo.get_response(response_id)
    if resp:
        require_patient(principal, resp.patient_id)
    return svc.clinician_review_response(
        response_id=response_id,
        clinician_actor_id=principal.actor_id,
        review_id=req.review_id,
        command_key=req.command_key,
        expected_obligation_revision=req.expected_obligation_revision,
        internal_notes=req.internal_notes,
    )


@workflow_router.post("/patient-companion/follow-up/responses/{response_id}/close-obligation")
async def medx_patient_companion_close(
    response_id: str,
    req: PatientCompanionCloseRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import require_clinician_review
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service
    from src.medical.workflow.access import require_patient

    require_clinician_review(principal)
    svc = get_follow_up_exchange_service()
    resp = svc._repo.get_response(response_id)
    if resp:
        require_patient(principal, resp.patient_id)
    return svc.close_obligation_with_reviewed_response(
        response_id=response_id,
        clinician_actor_id=principal.actor_id,
        command_key=req.command_key,
        expected_obligation_revision=req.expected_obligation_revision,
    )


@workflow_router.post("/patient-companion/follow-up/sharing/grant")
async def medx_patient_companion_sharing_grant(
    patient_id: str,
    req: PatientCompanionSharingRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import assert_patient_actor
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service

    assert_patient_actor(principal, patient_id)
    return get_follow_up_exchange_service().grant_sharing_consent(
        patient_id=patient_id,
        patient_actor_id=principal.actor_id,
        scope=req.scope,
        command_key=req.command_key,
    )


@workflow_router.post("/patient-companion/follow-up/sharing/revoke")
async def medx_patient_companion_sharing_revoke(
    patient_id: str,
    scope: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.follow_up_access import assert_patient_actor
    from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service

    assert_patient_actor(principal, patient_id)
    return get_follow_up_exchange_service().revoke_sharing_consent(
        patient_id=patient_id,
        scope=scope,
        patient_actor_id=principal.actor_id,
    )

# MX-03 convention export
router = workflow_router
