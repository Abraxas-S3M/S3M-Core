"""MEDX compliance evidence HTTP API (MX-55)."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.medical.compliance.api_service import (
    list_evidence_snapshot,
    request_evidence_pack,
    resolve_pack_download,
)
from src.medical.compliance.authz import require_compliance_capability
from src.medical.platform_hooks import append_audit
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/compliance", tags=["MEDX Compliance"])


class EvidencePackRequest(BaseModel):
    framework: str = Field(..., min_length=1, examples=["HIPAA"])


@router.get("/evidence")
async def list_compliance_evidence(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_compliance_capability(principal)
    payload = list_evidence_snapshot()
    append_audit(
        "compliance",
        "evidence_listed",
        {"actor_id": principal.actor_id, "control_count": len(payload.get("items") or [])},
    )
    return payload


@router.post("/evidence/packs", status_code=202)
async def create_evidence_pack(
    body: EvidencePackRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_compliance_capability(principal)
    try:
        result = request_evidence_pack(body.framework)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    append_audit(
        "compliance",
        "evidence_pack_requested",
        {
            "actor_id": principal.actor_id,
            "framework": body.framework,
            "pack_id": result.get("pack_id"),
        },
    )
    return result


@router.get("/evidence/packs/{pack_id}/download")
async def download_evidence_pack(
    pack_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> FileResponse:
    require_compliance_capability(principal)
    path = resolve_pack_download(pack_id)
    if path is None:
        raise HTTPException(status_code=404, detail="pack_not_found")
    return FileResponse(path, media_type="application/zip", filename=path.name)
