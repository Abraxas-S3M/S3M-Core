"""MEDX healthcare routes — synthetic FHIR only; isolated from military inference paths."""

from __future__ import annotations

import logging
from typing import Any, Dict, Union

from fastapi import APIRouter, HTTPException, Response

from src.api.medical_models import (
    FhirBundleImportRequest,
    MedxStatusResponse,
    Patient360Request,
    Patient360Response,
    PreflightResponse,
    RegistryResponse,
    RoleDeniedResponse,
)
from src.medical.case.authz import MedxViewerGrants
from src.medical.case.demo_view import render_historical_demo_page
from src.medical.case.service import get_medx_case_replay_service
from src.medical.clinical_safety import assert_role_allowed
from src.medical.flags import medx_api_enabled
from src.medical.orchestrator import get_medx_orchestrator
from src.medical.registry import MedxModelRegistry
from src.api.medical_forecast_routes import forecast_router
from src.api.medical_federated_research_routes import research_router as federated_research_router
from src.api.medical_research_routes import research_router as research_workspace_router
from src.api.medical_workflow_routes import workflow_router
from src.api.medical_site_policy_routes import site_policy_router
from src.api.medical_reminders_routes import reminders_router
from src.api.medical_deid_routes import router as deid_router
from src.api.medical_scheduling_routes import scheduling_router
from src.api.medical_me_routes import me_router
from src.api.medical_care_plans_routes import care_plans_router
from src.api.medical_reports_routes import reports_router
from src.api.medical_patient_inputs_routes import patient_inputs_router
from src.api.medical_military_routes import military_router
from src.api.medical_patients_routes import patients_router

LOGGER = logging.getLogger(__name__)

medical_router = APIRouter(prefix="/api/medx", tags=["MEDX Healthcare"])
medical_router.include_router(workflow_router)
medical_router.include_router(forecast_router)
medical_router.include_router(federated_research_router)
medical_router.include_router(research_workspace_router)
medical_router.include_router(site_policy_router)
medical_router.include_router(reminders_router)
medical_router.include_router(deid_router)
medical_router.include_router(scheduling_router)
medical_router.include_router(me_router)
medical_router.include_router(care_plans_router)
medical_router.include_router(reports_router)
medical_router.include_router(patient_inputs_router)
medical_router.include_router(military_router)
medical_router.include_router(patients_router)


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


@medical_router.get("/status", response_model=MedxStatusResponse)
async def medx_status() -> MedxStatusResponse:
    _ensure_api_enabled()
    return MedxStatusResponse(**get_medx_orchestrator().status())


@medical_router.get("/registry", response_model=RegistryResponse)
async def medx_registry() -> RegistryResponse:
    _ensure_api_enabled()
    summary = MedxModelRegistry.from_config().summary()
    return RegistryResponse(**summary)


@medical_router.get("/preflight", response_model=PreflightResponse)
async def medx_preflight(skip_r2: bool = True) -> PreflightResponse:
    _ensure_api_enabled()
    report = get_medx_orchestrator().preflight(skip_r2=skip_r2)
    return PreflightResponse(**report)


@medical_router.post(
    "/patient360",
    response_model=Union[Patient360Response, RoleDeniedResponse],
)
async def medx_patient_360(req: Patient360Request) -> Dict[str, Any]:
    _ensure_api_enabled()
    payload = get_medx_orchestrator().patient_360(seed=req.seed, role=req.role)
    if payload.get("error") == "role_denied":
        return payload
    return payload


@medical_router.get("/patient360/demo", response_model=Union[Patient360Response, RoleDeniedResponse])
async def medx_patient_360_demo(seed: int = 42) -> Dict[str, Any]:
    _ensure_api_enabled()
    return await medx_patient_360(Patient360Request(seed=seed, role="medx_demo"))


@medical_router.get("/audits")
async def medx_upstream_audits() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().upstream_audits()


@medical_router.get("/integrations")
async def medx_integrations(patient_id: str = "synthetic-demo") -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().integrations(patient_id=patient_id)


@medical_router.get("/admission")
async def medx_model_admission() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().model_admission()


@medical_router.get("/fhir/backend")
async def medx_fhir_backend() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().status()["fhir_backend"]


@medical_router.post("/fhir/bundles/import")
async def medx_fhir_bundle_import(req: FhirBundleImportRequest) -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().import_fhir_bundle(req.envelope)


@medical_router.get("/fhir/staging/status")
async def medx_fhir_staging_status() -> Dict[str, Any]:
    """Observability for MEDX-local FHIR staging rehearsal (no PHI in payload)."""
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_observability()


@medical_router.post("/fhir/staging/sync")
async def medx_fhir_staging_sync(resume: bool = True) -> Dict[str, Any]:
    """Run bounded fixture pull into authorized bundle intake — synthetic rehearsal only."""
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_sync(resume=resume)


@medical_router.get("/fhir/staging/preflight")
async def medx_fhir_staging_preflight() -> Dict[str, Any]:
    """Read-only site contract conformance against local fixture capability metadata."""
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_preflight()


@medical_router.get("/fhir/staging/operator/status")
async def medx_fhir_staging_operator_status() -> Dict[str, Any]:
    """Per-site operator snapshot: blocked stage, measurements, and available actions."""
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_operator_snapshot()


@medical_router.post("/fhir/staging/operator/process-handoffs")
async def medx_fhir_staging_operator_process_handoffs() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_process_handoffs()


@medical_router.post("/fhir/staging/operator/requeue-handoffs")
async def medx_fhir_staging_operator_requeue_handoffs(consumer: str | None = None) -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_requeue_handoffs(consumer=consumer)


@medical_router.post("/fhir/staging/operator/backup")
async def medx_fhir_staging_operator_backup(label: str = "operator-api") -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_backup(label=label)


@medical_router.post("/fhir/staging/operator/restore")
async def medx_fhir_staging_operator_restore(backup_dir: str) -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().fhir_staging_restore(backup_dir=backup_dir)


@medical_router.post("/fhir/staging/operator/run-scenarios")
async def medx_fhir_staging_operator_run_scenarios() -> Dict[str, Any]:
    """Execute controlled local failure drills (synthetic hospital staging profile)."""
    _ensure_api_enabled()
    import os

    from src.medical.fhir.staging_config import apply_pilot_database_env
    from src.medical.fhir.staging_operator_rehearsal import MedxStagingOperatorRehearsal

    apply_pilot_database_env()
    drill = MedxStagingOperatorRehearsal(
        intake_db=os.environ["S3M_MEDX_FHIR_INTAKE_DB"],
        checkpoint_db=os.environ["S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB"],
        profile_db=os.environ["S3M_MEDX_PROFILE_DB"],
        persistence_db=os.environ["MEDX_DB_PATH"],
        follow_up_db=os.environ.get("S3M_MEDX_FOLLOW_UP_DB"),
        case_db=os.environ.get("S3M_MEDX_CASE_DB"),
        change_brief_db=os.environ.get("MEDX_WORKFLOW_DB_PATH"),
        fresh_stores=False,
    )
    return drill.run_all_scenarios()


@medical_router.post("/fhir/intake/demo06")
async def medx_fhir_intake_demo06() -> Dict[str, Any]:
    """Fresh store, import Prompt 06 fixtures — original then amended radiology revision."""
    _ensure_api_enabled()
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    orch = get_medx_orchestrator()
    orch.reset_fhir_intake_store()
    original = (root / "fixtures/medical/fhir/demo06/demo06_original.envelope.json").read_text(encoding="utf-8")
    amended = (root / "fixtures/medical/fhir/demo06/demo06_amended.envelope.json").read_text(encoding="utf-8")
    import json

    first = orch.import_fhir_bundle(json.loads(original))
    second = orch.import_fhir_bundle(json.loads(amended))
    return {"original_import": first, "amended_import": second}


@medical_router.get("/pet/handoff")
async def medx_pet_handoff(role: str = "clinician") -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().pet_handoff(role=role)


@medical_router.post("/pet/deliver")
async def medx_pet_deliver(
    case_id: str, role: str = "clinician", feed_b_first: bool = False
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().pet_deliver_case(
        case_id=case_id, role=role, feed_b_first=feed_b_first
    )


@medical_router.get("/pet/timeline")
async def medx_pet_timeline(
    role: str = "clinician",
    tenant_id: str = "tenant-alpha-synthetic",
    internal_patient_id: str = "urn:medx:internal:patient:verified-001",
    granted_feeds: str | None = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().pet_timeline(
        role=role,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        granted_feeds=granted_feeds,
    )


@medical_router.get("/pet/candidates")
async def medx_pet_candidates(
    role: str = "clinician",
    tenant_id: str = "tenant-alpha-synthetic",
    internal_patient_id: str = "urn:medx:internal:patient:verified-001",
    feed_id: str | None = None,
    granted_feeds: str | None = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().pet_candidates(
        role=role,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        feed_id=feed_id,
        granted_feeds=granted_feeds,
    )


@medical_router.post("/pet/review")
async def medx_pet_review(
    action: str,
    relationship_id: str,
    role: str = "clinician",
    tenant_id: str = "tenant-alpha-synthetic",
    internal_patient_id: str = "urn:medx:internal:patient:verified-001",
    reviewer_id: str = "synthetic-reviewer",
    left_version: str = "v1",
    right_version: str = "v1",
    granted_feeds: str | None = None,
    finding_id: str | None = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().pet_review(
        action=action,
        relationship_id=relationship_id,
        role=role,
        tenant_id=tenant_id,
        internal_patient_id=internal_patient_id,
        reviewer_id=reviewer_id,
        left_version=left_version,
        right_version=right_version,
        granted_feeds=granted_feeds,
        finding_id=finding_id,
    )


@medical_router.get("/pet/change-brief")
async def medx_pet_change_brief(role: str = "auditor") -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().pet_change_brief(role=role)


_HISTORY_ROLES = ("clinician", "researcher", "auditor", "medx_demo")


def _history_grants(role: str, revoked_sources: str = "") -> MedxViewerGrants:
    revoked = [s.strip() for s in revoked_sources.split(",") if s.strip()]
    return MedxViewerGrants.from_role(role, revoked_sources=revoked)


def _ensure_history_role(role: str) -> None:
    if not assert_role_allowed(role, _HISTORY_ROLES):
        raise HTTPException(status_code=403, detail={"error": "role_denied", "role": role})


@medical_router.get("/cases/{case_id}/checkpoints")
async def medx_case_checkpoints(case_id: str, role: str = "medx_demo") -> Dict[str, Any]:
    """List durable review checkpoints for authorized historical replay."""
    _ensure_api_enabled()
    _ensure_history_role(role)
    service = get_medx_case_replay_service()
    try:
        return {"case_id": case_id, "checkpoints": service.list_checkpoints(case_id)}
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@medical_router.get("/cases/{case_id}/history")
async def medx_case_history(
    case_id: str,
    checkpoint_id: str,
    role: str = "medx_demo",
    revoked_sources: str = "",
) -> Dict[str, Any]:
    """Read-only projection fenced at the selected checkpoint."""
    _ensure_api_enabled()
    _ensure_history_role(role)
    grants = _history_grants(role, revoked_sources)
    service = get_medx_case_replay_service()
    try:
        return service.snapshot_at_checkpoint(checkpoint_id, grants)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@medical_router.get("/cases/{case_id}/history/demo", response_class=Response)
async def medx_case_history_demo(
    case_id: str,
    checkpoint_id: str,
    role: str = "medx_demo",
    revoked_sources: str = "",
) -> Response:
    """HTML demo view for historical checkpoint inspection."""
    _ensure_api_enabled()
    _ensure_history_role(role)
    grants = _history_grants(role, revoked_sources)
    snapshot = get_medx_case_replay_service().snapshot_at_checkpoint(checkpoint_id, grants)
    html = render_historical_demo_page(snapshot)
    return Response(content=html, media_type="text/html")


@medical_router.get("/cases/{case_id}/current")
async def medx_case_current(
    case_id: str, role: str = "medx_demo", revoked_sources: str = ""
) -> Dict[str, Any]:
    _ensure_api_enabled()
    _ensure_history_role(role)
    grants = _history_grants(role, revoked_sources)
    try:
        return get_medx_case_replay_service().current_chart(case_id, grants)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@medical_router.get("/cases/{case_id}/compare")
async def medx_case_compare(
    case_id: str,
    from_checkpoint_id: str,
    to_checkpoint_id: str,
    role: str = "medx_demo",
) -> Dict[str, Any]:
    _ensure_api_enabled()
    _ensure_history_role(role)
    grants = MedxViewerGrants.from_role(role)
    try:
        payload = get_medx_case_replay_service().compare_checkpoints(
            from_checkpoint_id, to_checkpoint_id, grants
        )
        if payload.get("case_id") != case_id:
            raise HTTPException(status_code=400, detail="case_id mismatch")
        return payload
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@medical_router.get("/fhir/terminology/catalog")
async def medx_fhir_terminology_catalog() -> Dict[str, Any]:
    """Reviewable mapping release catalog (synthetic registry digests only)."""
    _ensure_api_enabled()
    from src.medical.fhir.terminology.fixtures import catalog_summary, load_mapping_registry

    return {
        "releases": [r.to_dict() for r in load_mapping_registry()],
        "digests": catalog_summary(),
    }


@medical_router.post("/fhir/terminology/releases/{release_id}/dry-run")
async def medx_fhir_terminology_dry_run(release_id: str, patient_id: str | None = None) -> Dict[str, Any]:
    _ensure_api_enabled()
    from src.medical.fhir.terminology.service import get_site_terminology_service

    svc = get_site_terminology_service()
    svc.bootstrap_registry()
    return svc.dry_run_release(release_id, patient_id=patient_id)


@medical_router.get("/fhir/terminology/derived/{derived_id}/operator-view")
async def medx_fhir_terminology_operator_view(derived_id: str) -> Dict[str, Any]:
    _ensure_api_enabled()
    from src.medical.fhir.terminology.service import get_site_terminology_service

    try:
        return get_site_terminology_service().operator_view_for_derived(derived_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
