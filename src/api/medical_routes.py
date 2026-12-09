"""MEDX healthcare routes — synthetic FHIR only; isolated from military inference paths."""

from __future__ import annotations

import logging
from typing import Any, Dict, Union

from fastapi import APIRouter, HTTPException

from src.api.medical_models import (
    FhirBundleImportRequest,
    MedxStatusResponse,
    Patient360Request,
    Patient360Response,
    PreflightResponse,
    RegistryResponse,
    RoleDeniedResponse,
)
from src.medical.flags import medx_api_enabled
from src.medical.orchestrator import get_medx_orchestrator
from src.medical.registry import MedxModelRegistry
from src.api.medical_workflow_routes import workflow_router

LOGGER = logging.getLogger(__name__)

medical_router = APIRouter(prefix="/api/medx", tags=["MEDX Healthcare"])
medical_router.include_router(workflow_router)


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
