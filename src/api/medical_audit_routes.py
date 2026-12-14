"""MEDX platform audit log query API (MX-55)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from src.medical.platform_audit.authz import require_audit_reader
from src.medical.platform_audit.query import get_platform_audit_query_service
from src.medical.platform_hooks import append_audit
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/audit", tags=["MEDX Audit"])


@router.get("/events")
async def query_audit_events(
    domain: Optional[str] = Query(None),
    event: Optional[str] = Query(None),
    actor_id: Optional[str] = Query(None),
    patient_ref: Optional[str] = Query(None),
    from_: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = Query(None),
    cursor: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_audit_reader(principal)
    result = get_platform_audit_query_service().query_events(
        domain=domain,
        event=event,
        actor_id=actor_id,
        patient_ref=patient_ref,
        from_iso=from_,
        to_iso=to,
        cursor=cursor,
        limit=limit,
    )
    append_audit(
        "audit",
        "events_queried",
        {
            "actor_id": principal.actor_id,
            "filter_domain": domain,
            "filter_event": event,
            "result_count": len(result.get("items") or []),
            "chain_verified": bool((result.get("chain") or {}).get("verified")),
        },
    )
    return result
