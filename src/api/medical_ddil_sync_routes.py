"""MEDX DDIL offline-first sync API routes (MX-29)."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from src.medical.ddil_sync.authz import require_ddil_sync_reader
from src.medical.ddil_sync.models import (
    ApplyBundleResult,
    DdilSyncHealthResponse,
    EdgeProfileResponse,
    SealedSyncBundle,
    SyncPriorityClass,
    TransferChunk,
    TransferSessionState,
)
from src.medical.ddil_sync.service import DdilSyncService, get_ddil_sync_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

ddil_sync_router = APIRouter(prefix="/api/medical/ddil_sync", tags=["MEDX DDIL Sync"])
router = ddil_sync_router


class AppendFactRequest(BaseModel):
    patient_ref: str = Field(default="synthetic", max_length=128)
    fact: Dict[str, Any] = Field(default_factory=dict)
    priority: SyncPriorityClass = SyncPriorityClass.ROUTINE


class ExportBundleResponse(BaseModel):
    sealed: SealedSyncBundle
    draft_notice: str = Field(default="DRAFT — clinician review required")


class ChunkedExportResponse(BaseModel):
    session_id: str
    chunks: List[TransferChunk]


@router.get("/health", response_model=DdilSyncHealthResponse)
async def ddil_sync_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
) -> DdilSyncHealthResponse:
    require_ddil_sync_reader(principal)
    return service.health(principal=principal, patient_ref="synthetic")


@router.get("/edge-profile", response_model=EdgeProfileResponse)
async def ddil_sync_edge_profile(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
) -> EdgeProfileResponse:
    require_ddil_sync_reader(principal)
    return service.edge_profile()


@router.post("/records/clinical-fact")
async def ddil_sync_append_fact(
    body: AppendFactRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
) -> Dict[str, Any]:
    require_ddil_sync_reader(principal)
    record = service.append_clinical_fact(
        principal=principal,
        patient_ref=body.patient_ref,
        fact=body.fact,
        priority=body.priority,
    )
    return {"record": record.model_dump(mode="json"), "draft_notice": "DRAFT — clinician review required"}


@router.post("/bundles/export", response_model=ExportBundleResponse)
async def ddil_sync_export_bundle(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
    limit: int = 100,
) -> ExportBundleResponse:
    require_ddil_sync_reader(principal)
    sealed = service.export_bundle(principal=principal, patient_ref="synthetic", limit=limit)
    return ExportBundleResponse(sealed=sealed)


@router.post("/bundles/apply", response_model=ApplyBundleResult)
async def ddil_sync_apply_bundle(
    sealed: SealedSyncBundle,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
) -> ApplyBundleResult:
    require_ddil_sync_reader(principal)
    return service.apply_bundle(sealed, principal=principal, patient_ref="synthetic")


@router.post("/transfer/chunk", response_model=TransferSessionState)
async def ddil_sync_receive_chunk(
    chunk: TransferChunk,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
) -> TransferSessionState:
    require_ddil_sync_reader(principal)
    return service.receive_chunk(chunk)


@router.get("/reconciliation/tasks")
async def ddil_sync_reconciliation_tasks(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
) -> Dict[str, Any]:
    require_ddil_sync_reader(principal)
    tasks = service.list_reconciliation_tasks()
    return {"tasks": tasks, "draft_notice": "DRAFT — clinician review required"}


@router.post("/transfer/export-chunked", response_model=ChunkedExportResponse)
async def ddil_sync_chunked_export(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    service: DdilSyncService = Depends(get_ddil_sync_service),
    limit: int = 100,
    priority: SyncPriorityClass = SyncPriorityClass.CRITICAL,
) -> ChunkedExportResponse:
    require_ddil_sync_reader(principal)
    sealed = service.export_bundle(principal=principal, patient_ref="synthetic", limit=limit)
    session_id, chunks = service.begin_chunked_export(sealed, priority=priority)
    return ChunkedExportResponse(session_id=session_id, chunks=chunks)
