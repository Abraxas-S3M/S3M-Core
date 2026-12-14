"""MEDX platform system routes — router discovery report for operators."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from src.api.medical_router_registry import discover_medical_routers, iter_http_paths, list_router_import_failures
from src.medical.identity.dependencies import get_medx_principal_with_fixture
from src.medical.system_status import build_system_status
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/system", tags=["MEDX System"])

# Legacy alias for imports that predate MX-03 convention.
system_router = router


def _require_admin(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.POLICY_ADMIN):
        raise HTTPException(status_code=403, detail="MEDX policy admin capability required")


@router.get("/status")
async def system_status(
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_with_fixture),
) -> Dict[str, Any]:
    _ = principal
    return build_system_status()


@router.get("/routers")
async def list_medical_routers(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Synthetic operator view of discovered MEDX route modules and import failures."""
    _require_admin(principal)
    modules: List[Dict[str, Any]] = []
    for item in discover_medical_routers():
        row: Dict[str, Any] = {"module": item.module, "ok": item.ok}
        if item.import_error:
            row["import_error"] = item.import_error
        if item.router is not None:
            row["paths"] = sorted(iter_http_paths(item.router))
        modules.append(row)
    return {
        "modules": modules,
        "import_failures": list_router_import_failures(),
        "draft_notice": "DRAFT — clinician review required",
    }
