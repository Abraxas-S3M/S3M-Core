"""MEDX workflow demo routes — fixture auth, persisted SQLite, synthetic only."""

from __future__ import annotations

from typing import Any, Dict, Optional

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from src.api.medical_models import (
    PatientCompanionCreateRequest,
    PatientCompanionResponseSubmit,
    PatientCompanionReviewRequest,
    PatientCompanionSharingRequest,
)
from src.api.medx_workflow_models import WorkflowSeedRequest
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract
from src.medical.persistence.store import get_medx_store
from src.medical.workflow.checkpoint_service import submit_producer_contract
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.findings_service import get_findings_workflow_service
from src.medical.workflow.principal_adapter import to_pet_principal
from src.medical.pet.errors import MedxPetForbiddenError
from src.medical.workflow.service import build_authorized_patient_360
from src.medical.workflow.intake import submit_report_amendment
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.seed_demo import (
    FOLLOWUP_RECORD_ID,
    IMAGING_RECORD_ID,
    body_after_material_amendment,
    body_after_unrelated_edit,
    reset_demo_database,
    seed_demo_workflow,
)
from src.medical.workflow.tasks_service import (
    acknowledge_task,
    close_task_with_review,
    default_demo_task_id,
    transfer_task,
)
from src.medical.imaging.connector import connector_snapshot
from src.medical.imaging.media import load_media_bytes
from src.medical.imaging.review_service import access_probe_study, multimodal_review_panel
from src.medical.imaging.store import ensure_imaging_schema, fetch_instance, fetch_study
from src.medical.pet.personal_baseline_service import get_personal_baseline_service
from src.medical.workflow.models import ClinicianReviewAction
from src.medical.workflow.review_factory import get_demo_specialist_review_service
from src.medical.workflow.specialist_review_service import STABLE_ROUTE_DECISION_ID, refresh_proposal_comparisons
from src.medical.workflow.views import change_brief_view, follow_up_inbox_view, patient_timeline_view
from src.medical.workflow.demo_patient import resolve_demo_patient_id
from src.medical.genomics.constants import PATIENT_GENOMICS_PRIMARY
from src.medical.genomics.genetics_view import (
    genetics_queue_summary,
    genetics_review_item_before_update,
    genetics_review_panel,
)
from src.medical.genomics.review_bridge import apply_reviewer_action
from src.medical.genomics.seed import seed_genomics_demo_case
from src.medical.genomics.watch_service import GenomicReinterpretationWatchService

demo_router = APIRouter(prefix="/demo", tags=["MEDX Workflow Demo"])


class AmendmentRequest(BaseModel):
    record_id: str = Field(default=IMAGING_RECORD_ID, max_length=128)


class TransferRequest(BaseModel):
    new_owner_actor_id: str = Field(..., min_length=1, max_length=128)


class CloseTaskRequest(BaseModel):
    closing_record_id: str = Field(..., min_length=1, max_length=128)
    review_notes: str = Field(default="", max_length=4096)


class ClinicianReviewRequest(BaseModel):
    action: ClinicianReviewAction
    expected_candidate_id: Optional[str] = Field(default=None, max_length=128)
    expected_candidate_revision: Optional[int] = Field(default=None, ge=1)
    expected_evidence_revision_id: str = Field(..., min_length=1, max_length=128)
    corrected_summary: Optional[str] = Field(default=None, max_length=4096)
    dismiss_reason: Optional[str] = Field(default=None, max_length=2048)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    propose_follow_up: bool = False
    follow_up_reason: Optional[str] = Field(default=None, max_length=2048)
    follow_up_owner_actor_id: Optional[str] = Field(default=None, max_length=128)


@demo_router.get("/patient360")
async def medx_workflow_demo_patient_360(
    seed: int = 42,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return build_authorized_patient_360(principal=principal, seed=seed)


@demo_router.post("/seed-demo")
async def medx_demo_findings_seed(
    req: WorkflowSeedRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    pet = to_pet_principal(principal)
    service = get_findings_workflow_service()

    def _run() -> Dict[str, Any]:
        try:
            return service.seed_demo(pet, patient_id=req.patient_id)
        except MedxPetForbiddenError as exc:
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail=str(exc)) from exc

    return await asyncio.to_thread(_run)


@demo_router.post("/producer/fixture")
async def medx_workflow_producer_fixture(
    seed: int = 42,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    store = get_medx_store()
    contract = build_deterministic_producer_contract(tenant_id=principal.tenant_id, seed=seed)
    return submit_producer_contract(
        principal=principal, store=store, contract_body=contract.to_dict()
    )


@demo_router.post("/seed")
async def medx_demo_seed(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    summary = seed_demo_workflow()
    summary["seeded_by"] = principal.actor_id
    return summary


@demo_router.post("/reset")
async def medx_demo_reset(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    reset_demo_database()
    summary = seed_demo_workflow()
    summary["reset_by"] = principal.actor_id
    return summary


@demo_router.get("/timeline")
async def medx_demo_timeline(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return patient_timeline_view(principal=principal)


@demo_router.get("/personal-baseline")
async def medx_demo_personal_baseline(
    checkpoint_at: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    patient_id = resolve_demo_patient_id()
    from datetime import datetime, timezone

    ckpt = checkpoint_at or datetime.now(timezone.utc).isoformat()
    return get_personal_baseline_service().compute_and_persist(
        principal=principal,
        patient_id=patient_id,
        checkpoint_at=ckpt,
        change_trigger="demo_api",
    )


@demo_router.get("/observations/{revision_id}")
async def medx_demo_observation_evidence(
    revision_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    patient_id = resolve_demo_patient_id()
    evidence = get_personal_baseline_service().evidence_for_revision(
        principal=principal, patient_id=patient_id, revision_id=revision_id
    )
    if evidence is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="observation_revision_not_found")
    return evidence


@demo_router.get("/change-brief")
async def medx_demo_change_brief(
    impact_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return change_brief_view(principal=principal, impact_id=impact_id)


@demo_router.get("/follow-up-inbox")
async def medx_demo_follow_up_inbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return follow_up_inbox_view(principal=principal)


@demo_router.get("/follow-up-team-inbox")
async def medx_demo_follow_up_team_inbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.follow_up.team_inbox.service import get_follow_up_team_inbox_service
    from src.medical.workflow.team_inbox_access import team_inbox_for_principal

    return team_inbox_for_principal(principal=principal, service=get_follow_up_team_inbox_service())


@demo_router.post("/controls/unrelated-edit")
async def medx_demo_unrelated_edit(
    req: AmendmentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return submit_report_amendment(
        principal=principal,
        record_id=req.record_id,
        new_body=body_after_unrelated_edit(),
        intake_kind="unrelated_edit",
    )


def _current_record_body(record_id: str) -> str:
    migrate_schema()
    row = get_medx_workflow_connection().execute(
        "SELECT body_text FROM medx_record WHERE record_id = ?", (record_id,)
    ).fetchone()
    if row is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Record not found")
    return str(row["body_text"])


@demo_router.post("/controls/material-amendment")
async def medx_demo_material_amendment(
    req: AmendmentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    current = _current_record_body(req.record_id)
    return submit_report_amendment(
        principal=principal,
        record_id=req.record_id,
        new_body=body_after_material_amendment(current),
        intake_kind="material_amendment",
    )


@demo_router.post("/controls/replay-amendment")
async def medx_demo_replay_amendment(
    req: AmendmentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    current = _current_record_body(req.record_id)
    return submit_report_amendment(
        principal=principal,
        record_id=req.record_id,
        new_body=body_after_material_amendment(current),
        intake_kind="replay_amendment",
    )


@demo_router.post("/tasks/{task_id}/acknowledge")
async def medx_demo_acknowledge_task(
    task_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return acknowledge_task(principal=principal, task_id=task_id)


@demo_router.post("/tasks/{task_id}/transfer")
async def medx_demo_transfer_task(
    task_id: str,
    req: TransferRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return transfer_task(
        principal=principal, task_id=task_id, new_owner_actor_id=req.new_owner_actor_id
    )


@demo_router.post("/tasks/{task_id}/close")
async def medx_demo_close_task(
    task_id: str,
    req: CloseTaskRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return close_task_with_review(
        principal=principal,
        task_id=task_id,
        closing_record_id=req.closing_record_id,
        review_notes=req.review_notes,
    )


@demo_router.get("/meta")
async def medx_demo_meta(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return {
        "synthetic": True,
        "default_task_id": default_demo_task_id(),
        "default_record_id": IMAGING_RECORD_ID,
        "followup_record_id": FOLLOWUP_RECORD_ID,
        "default_route_decision_id": STABLE_ROUTE_DECISION_ID,
        "fixture_actor": principal.actor_id,
        "multimodal_review_path": "/api/medx/workflow/demo/multimodal-review",
        "imaging_connectors": connector_snapshot(),
    }


@demo_router.get("/multimodal-review")
async def medx_demo_multimodal_review(
    selected_study_key: Optional[str] = None,
    report_revision_id: Optional[str] = None,
    checkpoint_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return multimodal_review_panel(
        principal=principal,
        selected_study_key=selected_study_key,
        report_revision_id=report_revision_id,
        checkpoint_id=checkpoint_id,
    )


@demo_router.get("/imaging/access/{study_key:path}")
async def medx_demo_imaging_access_probe(
    study_key: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return access_probe_study(principal=principal, study_key=study_key)


def _serve_instance_media(
    *,
    principal: MedxWorkflowPrincipal,
    instance_key: str,
    thumbnail: bool,
) -> Response:
    ensure_imaging_schema()
    conn = get_medx_workflow_connection()
    inst = fetch_instance(conn, instance_key)
    if inst is None:
        raise HTTPException(status_code=404, detail="Instance not found")
    study = fetch_study(conn, str(inst["study_key"]))
    if study is None:
        raise HTTPException(status_code=404, detail="Study not found")
    rel = inst["thumbnail_relative_path"] if thumbnail else inst["media_relative_path"]
    data, content_type, meta = load_media_bytes(
        principal=principal,
        bound_patient_id=str(study["patient_id"]),
        patient_binding_verified=bool(study["patient_binding_verified"]),
        source_system=str(inst["source_system"]),
        relative_path=str(rel) if rel else None,
        entity_kind="instance",
        entity_key=instance_key,
    )
    if data is None:
        import json

        reasons = meta.get("reasons") or []
        missing = any(r.get("reason_code") == "media_missing" for r in reasons)
        status_code = 404 if missing else 403
        return Response(
            content=json.dumps(meta),
            media_type="application/json",
            status_code=status_code,
        )
    return Response(content=data, media_type=content_type)


@demo_router.get("/imaging/media/{instance_key:path}")
async def medx_demo_imaging_media(
    instance_key: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Response:
    return _serve_instance_media(principal=principal, instance_key=instance_key, thumbnail=False)


@demo_router.get("/imaging/thumbnail/{instance_key:path}")
async def medx_demo_imaging_thumbnail(
    instance_key: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Response:
    return _serve_instance_media(principal=principal, instance_key=instance_key, thumbnail=True)


@demo_router.get("/route-decisions/{route_decision_id}")
async def medx_demo_route_decision(
    route_decision_id: str,
    include_restricted: bool = False,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    svc = get_demo_specialist_review_service()
    return svc.route_decision_view(
        principal=principal,
        route_decision_id=route_decision_id,
        include_restricted=include_restricted,
    )


@demo_router.post("/route-decisions/{route_decision_id}/refresh-comparison")
async def medx_demo_refresh_route_comparison(
    route_decision_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    svc = get_demo_specialist_review_service()
    return refresh_proposal_comparisons(svc, route_decision_id)


@demo_router.post("/route-decisions/{route_decision_id}/review")
async def medx_demo_submit_review(
    route_decision_id: str,
    req: ClinicianReviewRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    svc = get_demo_specialist_review_service()
    follow_up = None
    if req.propose_follow_up:
        follow_up = {
            "propose_follow_up": True,
            "reason": req.follow_up_reason,
            "owner_actor_id": req.follow_up_owner_actor_id,
        }
    return svc.submit_review_command(
        principal=principal,
        route_decision_id=route_decision_id,
        action=req.action,
        expected_candidate_id=req.expected_candidate_id,
        expected_candidate_revision=req.expected_candidate_revision,
        expected_evidence_revision_id=req.expected_evidence_revision_id,
        corrected_summary=req.corrected_summary,
        dismiss_reason=req.dismiss_reason,
        idempotency_key=req.idempotency_key,
        follow_up=follow_up,
    )


@demo_router.get("/patient-companion/follow-up/home")
async def medx_demo_patient_companion_home(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.api.medical_workflow_routes import medx_patient_companion_home

    return await medx_patient_companion_home(patient_id=patient_id, principal=principal)


@demo_router.post("/patient-companion/follow-up/requests")
async def medx_demo_patient_companion_create(
    req: PatientCompanionCreateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.api.medical_workflow_routes import medx_patient_companion_create_request

    return await medx_patient_companion_create_request(req=req, principal=principal)


@demo_router.post("/patient-companion/follow-up/requests/{request_id}/responses")
async def medx_demo_patient_companion_respond(
    request_id: str,
    req: PatientCompanionResponseSubmit,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.api.medical_workflow_routes import medx_patient_companion_submit_response

    return await medx_patient_companion_submit_response(request_id=request_id, req=req, principal=principal)


@demo_router.post("/patient-companion/follow-up/sharing/grant")
async def medx_demo_patient_companion_sharing_grant(
    patient_id: str,
    req: PatientCompanionSharingRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.api.medical_workflow_routes import medx_patient_companion_sharing_grant

    return await medx_patient_companion_sharing_grant(patient_id=patient_id, req=req, principal=principal)


@demo_router.post("/patient-companion/follow-up/responses/{response_id}/review")
async def medx_demo_patient_companion_review(
    response_id: str,
    req: PatientCompanionReviewRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.api.medical_workflow_routes import medx_patient_companion_review_response

    return await medx_patient_companion_review_response(response_id=response_id, req=req, principal=principal)


class GenomicsIngestRequest(BaseModel):
    fixture_name: str = Field(..., min_length=1, max_length=256)


class GenomicsReviewActionRequest(BaseModel):
    action: str = Field(..., pattern="^(acknowledge|defer|request_clarification|record_interpretation)$")
    notes: str = Field(default="", max_length=4096)


@demo_router.post("/genomics/seed")
async def medx_demo_genomics_seed(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    migrate_schema()
    conn = get_medx_workflow_connection()
    summary = seed_genomics_demo_case(conn)
    return {"synthetic": True, "principal": principal.actor_id, **summary}


@demo_router.post("/genomics/ingest-release")
async def medx_demo_genomics_ingest(
    req: GenomicsIngestRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    watch = GenomicReinterpretationWatchService()
    result = await asyncio.to_thread(watch.ingest_release_fixture, req.fixture_name)
    return {"synthetic": True, "ingested_by": principal.actor_id, **result}


@demo_router.get("/genomics/queue-summary")
async def medx_demo_genomics_queue_summary(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return await asyncio.to_thread(genetics_queue_summary, principal=principal)


@demo_router.get("/genomics/review-panel")
async def medx_demo_genomics_review_panel(
    patient_id: str = PATIENT_GENOMICS_PRIMARY,
    review_item_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return await asyncio.to_thread(
        genetics_review_panel,
        principal=principal,
        patient_id=patient_id,
        review_item_id=review_item_id,
    )


@demo_router.get("/genomics/review-panel/before-update")
async def medx_demo_genomics_before_update(
    patient_id: str = PATIENT_GENOMICS_PRIMARY,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return await asyncio.to_thread(
        genetics_review_item_before_update,
        principal=principal,
        patient_id=patient_id,
    )


@demo_router.post("/genomics/review-items/{review_item_id}/actions")
async def medx_demo_genomics_review_action(
    review_item_id: str,
    req: GenomicsReviewActionRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    conn = get_medx_workflow_connection()
    item = await asyncio.to_thread(
        apply_reviewer_action,
        conn,
        review_item_id=review_item_id,
        actor_id=principal.actor_id,
        action=req.action,
        notes=req.notes,
    )
    conn.commit()
    return {"synthetic": True, "review_item": item}


@demo_router.post("/controls/revoke-restricted-source")
async def medx_demo_revoke_restricted_source(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Demo control: mark contradicting edge restricted to exercise permission boundaries."""
    from src.medical.workflow.demo_change_brief_bridge import demo_finding_constants

    svc = get_demo_specialist_review_service()
    meta = demo_finding_constants()
    svc.store.set_edge_restricted(meta["edge_nodule"], True)
    return {"synthetic": True, "restricted_edge": meta["edge_nodule"]}


@demo_router.post("/access-lifecycle/seed")
async def medx_demo_access_lifecycle_seed(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.access_lifecycle.policy import load_access_lifecycle_policy
    from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    svc = get_medx_access_lifecycle_service()
    grant_ids = svc.seed_fixture_site()
    site = load_access_lifecycle_policy().get("site") or {}
    return {
        "synthetic": True,
        "site_id": site.get("id"),
        "grant_ids": grant_ids,
        "admin_href": "/medx-demo/access_admin.html",
    }


@demo_router.get("/model-governance/mg05/providers")
async def medx_demo_mg05_providers_admin(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.model_governance.mg05_service import mg05_admin_providers_view

    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    return mg05_admin_providers_view()


@demo_router.get("/access-lifecycle/admin")
async def medx_demo_access_lifecycle_admin(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.access_lifecycle.models import AccessCheckContext, CheckSurface
    from src.medical.access_lifecycle.policy import load_access_lifecycle_policy
    from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

    svc = get_medx_access_lifecycle_service()
    site = load_access_lifecycle_policy().get("site") or {}
    tenant_id = str(site.get("tenant_id") or principal.tenant_id)
    site_id = str(site.get("id") or "synthetic-site-riverdale")
    decision = svc.evaluate(
        principal,
        AccessCheckContext(surface=CheckSurface.ADMIN_AUDIT_VIEW, action="read"),
        record_audit=True,
    )
    if not decision.allowed:
        raise HTTPException(status_code=403, detail="audit view denied")
    payload = svc.admin_site_view(tenant_id=tenant_id, site_id=site_id)
    payload["admin_actor"] = principal.actor_id
    return payload


@demo_router.post("/access-lifecycle/withdraw-sharing")
async def medx_demo_withdraw_patient_sharing(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Fixture policy exercise: revoke optional device sharing; audit history remains for reviewers."""
    from src.medical.access_lifecycle.fixtures import FIXTURE_GRANT_IDS
    from src.medical.access_lifecycle.policy import load_access_lifecycle_policy
    from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

    svc = get_medx_access_lifecycle_service()
    wpolicy = load_access_lifecycle_policy()
    grant_id = FIXTURE_GRANT_IDS["patient_sharing_device"]
    revised = svc.revoke_grant(
        grant_id=grant_id,
        issuer_actor_id=principal.actor_id,
        decision_basis={
            "basis": "patient_sharing_withdrawal",
            "policy_id": wpolicy.get("policy_id"),
            "preserve_audit": (wpolicy.get("sharing_withdrawal") or {}).get(
                "preserve_audit_for_reviewers"
            ),
        },
    )
    return {"synthetic": True, "revoked_grant": revised.to_public_dict()}


class FollowUpActionBody(BaseModel):
    action: str = Field(..., min_length=1, max_length=64)
    obligation_id: Optional[str] = None
    proposed_owner_id: Optional[str] = None
    command_key: Optional[str] = None
    expected_revision: Optional[int] = Field(default=None, ge=1)
    role: Optional[str] = None
    patient_id: Optional[str] = None
    finding_id: Optional[str] = None
    owner_id: Optional[str] = None


@demo_router.post("/follow-up/actions")
async def medx_demo_follow_up_action(
    req: FollowUpActionBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.follow_up.service import get_follow_up_inbox_service
    from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
    from src.medical.workflow.access import dispatch_follow_up_action

    payload = req.model_dump(exclude_none=True)
    return dispatch_follow_up_action(
        principal=principal,
        router=FollowUpWorkflowRouter(get_follow_up_inbox_service()),
        service=get_follow_up_inbox_service(),
        payload=payload,
    )


@demo_router.get("/care-episode/state")
async def medx_demo_care_episode_state(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.care_episode_acceptance.constants import SYNTHETIC_OBLIGATION_SHIFT_ID, SYNTHETIC_TASK_ID
    from src.medical.follow_up.service import get_follow_up_inbox_service

    inbox = get_follow_up_inbox_service().get_obligation(SYNTHETIC_OBLIGATION_SHIFT_ID)
    return {
        "synthetic": True,
        "fixture_actor": principal.actor_id,
        "stable_task_id": SYNTHETIC_TASK_ID,
        "shift_obligation": inbox,
    }


@demo_router.post("/care-episode/operator/restore")
async def medx_demo_operator_restore(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Restore paused synthetic site processing and preserve handoff identifiers."""
    import os

    from src.medical.fhir.staging_config import clear_fhir_staging_local_config_cache
    from src.medical.fhir.staging_operator_snapshot import build_operator_site_snapshot
    from src.medical.fhir.staging_checkpoint import get_staging_checkpoint_store
    from src.medical.synthetic_case.constants import DEMO06_CASE_ID, WORKFLOW_FINDING_ID
    from src.medical.synthetic_case.service import SyntheticCaseService

    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="operator restore requires import capability")
    os.environ.pop("S3M_MEDX_FHIR_STAGING_OPERATIONAL_STATUS", None)
    clear_fhir_staging_local_config_cache()
    case = SyntheticCaseService()
    recovered = case.process_pending_handoffs()
    snapshot_before = build_operator_site_snapshot(get_staging_checkpoint_store(), case_service=case)
    retry = case.process_pending_handoffs()
    handoff = case._handoff
    mapped = handoff.resolve_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="finding_legacy_seed",
        store_name="workflow_findings_mapped",
    )
    return {
        "synthetic": True,
        "restored_by": principal.actor_id,
        "site_state_before": snapshot_before.get("site_observable_state"),
        "recovered_handoffs": recovered,
        "retry_handoffs": retry,
        "preserved_identities": {
            "demo_task_id": default_demo_task_id(),
            "workflow_finding_id": WORKFLOW_FINDING_ID,
            "finding_legacy_mapped": mapped,
        },
    }


@demo_router.post("/care-episode/referral/seed")
async def medx_demo_care_episode_referral_seed(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Seed synthetic radiology open follow-up inside authorized referral fixture scope."""
    from src.medical.case.store import MedxCaseStore
    from src.medical.care_episode.referral.fixtures import seed_referral_episode
    from src.medical.care_episode.referral.policy import CareEpisodeReferralPolicy
    from src.medical.follow_up.service import get_follow_up_inbox_service
    from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter

    policy = CareEpisodeReferralPolicy.load()
    if principal.actor_id != policy.fixture_scope.sending_team_actor:
        raise HTTPException(status_code=403, detail="sending radiology fixture required")
    router = FollowUpWorkflowRouter(get_follow_up_inbox_service())
    case_store = MedxCaseStore(":memory:")
    seeded = seed_referral_episode(router=router, case_store=case_store, policy=policy)
    seeded["seeded_by"] = principal.actor_id
    seeded["synthetic"] = True
    return seeded

# MX-03 convention export
router = demo_router
