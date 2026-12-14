"""Clinician patient search under /api/medx/patients (MX-55)."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query

from src.medical.console.authz import require_patient_read
from src.medical.console.patient_search import search_patients
from src.medical.flags import medx_api_enabled
from src.medical.identity.dependencies import get_medx_principal_with_fixture
from src.medical.platform_hooks import append_audit
from src.medical.workflow.principal import MedxWorkflowPrincipal

patients_router = APIRouter(prefix="/patients", tags=["MEDX Patients"])
router = patients_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@patients_router.get("")
async def search_clinician_patients(
    query: str = Query(..., min_length=1),
    limit: int = Query(20, ge=1, le=50),
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_with_fixture),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_patient_read(principal)
    rows = search_patients(principal=principal, query=query, limit=limit)
    append_audit(
        "console",
        "patient_search",
        {
            "actor_id": principal.actor_id,
            "tenant_id": principal.tenant_id,
            "query_length": len(query.strip()),
            "result_count": len(rows),
        },
    )
    return {"synthetic": True, "items": rows}
