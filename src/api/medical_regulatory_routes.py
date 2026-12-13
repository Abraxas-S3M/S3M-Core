"""Regulatory function registry for MEDX clinical-mode UI gating (MX-53)."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from src.medical.identity.dependencies import get_medx_principal_strict
from src.medical.regulatory.boundary import (
    device_candidate_allowed,
    get_intended_use_doc,
    list_registered_regulatory_functions,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/regulatory", tags=["MEDX Regulatory"])


@router.get("/functions")
async def list_regulatory_functions(
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_strict),
) -> Dict[str, List[Dict[str, Any]]]:
    _ = principal
    items: List[Dict[str, Any]] = []
    for meta in list_registered_regulatory_functions():
        doc = get_intended_use_doc(meta.module)
        items.append(
            {
                "function": meta.endpoint_name,
                "module": meta.module,
                "audience": meta.audience,
                "regulatory_class": str(doc.get("regulatory_class") or ""),
                "device_candidate_allowed": device_candidate_allowed(meta.module),
            }
        )
    return {"functions": items}
