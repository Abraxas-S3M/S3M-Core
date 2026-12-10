"""Object-level MEDX workflow access — scope retrieval and mutation together."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException

from src.medical.follow_up.errors import NotFoundError
from src.medical.follow_up.service import FollowUpInboxService
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.persistence.store import MedxPersistenceStore
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.principal_adapter import follow_up_role_hint


def require_patient(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied for workflow principal")


def require_source(principal: MedxWorkflowPrincipal, source_id: str) -> None:
    if not principal.allows_source(source_id):
        raise HTTPException(status_code=403, detail="Source grant denied for workflow principal")


def reject_impersonation(principal: MedxWorkflowPrincipal, claimed_actor: Optional[str]) -> None:
    if claimed_actor is None:
        return
    claimed = claimed_actor.strip()
    if claimed and claimed != principal.actor_id:
        raise HTTPException(status_code=403, detail="Actor identity must match authenticated principal")


def load_scoped_follow_up_task(store: MedxPersistenceStore, *, principal: MedxWorkflowPrincipal, task_id: str) -> Dict[str, Any]:
    row = store.get_follow_up_task(task_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Follow-up task not found")
    if str(row["tenant_id"]) != principal.tenant_id:
        raise HTTPException(status_code=403, detail="Task tenant mismatch")
    patient_id = row.get("patient_id")
    if patient_id and not principal.allows_patient(str(patient_id)):
        raise HTTPException(status_code=403, detail="Patient access denied for task")
    return row


def filter_inbox_payload(
    payload: Dict[str, Any],
    *,
    principal: MedxWorkflowPrincipal,
) -> Dict[str, Any]:
    items = [
        item
        for item in payload.get("items") or []
        if principal.allows_patient(str(item.get("patient_id") or ""))
    ]
    totals = {
        "count": len(items),
        "open": sum(1 for i in items if i.get("status") == "open"),
        "pending_transfer": sum(1 for i in items if i.get("status") == "pending_transfer"),
        "closed": sum(1 for i in items if i.get("status") == "closed"),
        "overdue": sum(1 for i in items if i.get("is_overdue")),
    }
    return {
        **payload,
        "items": items,
        "totals": totals,
        "viewer_id": principal.actor_id,
    }


def follow_up_inbox_for_principal(
    *,
    principal: MedxWorkflowPrincipal,
    router: FollowUpWorkflowRouter,
    role: str,
    status: Optional[str],
    patient_id: Optional[str],
    overdue_only: bool,
    viewer_id: Optional[str],
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    reject_impersonation(principal, viewer_id)
    if patient_id:
        require_patient(principal, patient_id)
    role_hint = follow_up_role_hint(principal, role)
    raw = router.query_inbox(
        {
            "viewer_id": principal.actor_id,
            "role": role_hint,
            "status": status,
            "patient_id": patient_id,
            "overdue_only": overdue_only,
        }
    )
    return filter_inbox_payload(raw, principal=principal)


def follow_up_obligation_for_principal(
    *,
    principal: MedxWorkflowPrincipal,
    service: FollowUpInboxService,
    obligation_id: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    try:
        obligation = service.get_obligation(obligation_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    require_patient(principal, str(obligation.get("patient_id") or ""))
    return {"ok": True, "obligation": obligation}


def dispatch_follow_up_action(
    *,
    principal: MedxWorkflowPrincipal,
    router: FollowUpWorkflowRouter,
    service: FollowUpInboxService,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    action = str(payload.get("action") or "").strip().lower()
    if action in ("seed_finding", "record_impact", "register_result", "reconcile"):
        if not principal.has_capability(MedxCapability.IMPORT):
            raise HTTPException(status_code=403, detail="MEDX import capability required")
    elif action in ("acknowledge", "result_review", "close"):
        if not principal.has_capability(MedxCapability.REVIEW):
            raise HTTPException(status_code=403, detail="MEDX review capability required")
    elif action in ("propose_transfer",):
        if not principal.has_capability(MedxCapability.ASSIGNMENT):
            raise HTTPException(status_code=403, detail="MEDX assignment capability required")
    elif action in ("accept_transfer", "cancel_transfer", "result_arrival"):
        if not principal.has_capability(MedxCapability.REVIEW) and not principal.has_capability(
            MedxCapability.ASSIGNMENT
        ):
            raise HTTPException(status_code=403, detail="MEDX review or assignment capability required")
    else:
        raise HTTPException(status_code=400, detail="unknown follow-up action")

    patient_id = payload.get("patient_id")
    if patient_id:
        require_patient(principal, str(patient_id))

    reject_impersonation(principal, str(payload.get("actor_id")) if payload.get("actor_id") else None)
    if payload.get("owner_id"):
        reject_impersonation(principal, str(payload.get("owner_id")))
    if action == "seed_finding":
        payload = {**payload, "owner_id": principal.actor_id}

    if action == "propose_transfer":
        proposed = str(payload.get("proposed_owner_id") or "").strip()
        if not proposed:
            raise HTTPException(status_code=400, detail="proposed_owner_id required")
    elif action == "accept_transfer":
        ob_id = str(payload.get("obligation_id") or "")
        try:
            obligation = service.get_obligation(ob_id)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        require_patient(principal, str(obligation.get("patient_id") or ""))
        proposed = str((obligation.get("pending_transfer") or {}).get("proposed_owner_id") or "")
        if proposed and proposed != principal.actor_id:
            raise HTTPException(status_code=403, detail="Transfer recipient does not match authenticated actor")

    if payload.get("obligation_id"):
        try:
            ob = service.get_obligation(str(payload["obligation_id"]))
            require_patient(principal, str(ob.get("patient_id") or ""))
        except NotFoundError:
            pass

    payload = {**payload, "actor_id": principal.actor_id}
    result = router.dispatch(payload)
    if not result.get("ok"):
        err = str(result.get("error") or "")
        if err == "NotFoundError":
            raise HTTPException(status_code=404, detail=result.get("detail", err))
        raise HTTPException(status_code=409, detail=result)
    if "obligation" in result and isinstance(result["obligation"], dict):
        pid = result["obligation"].get("patient_id")
        if pid and not principal.allows_patient(str(pid)):
            raise HTTPException(status_code=403, detail="Patient access denied")
    return result


def list_notifications_for_principal(
    *,
    principal: MedxWorkflowPrincipal,
    service: FollowUpInboxService,
    recipient_id: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    reject_impersonation(principal, recipient_id)
    notes = service.list_notifications(principal.actor_id)
    from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

    lifecycle = get_medx_access_lifecycle_service()
    filtered = []
    for n in notes:
        pid = str(n.get("patient_id") or "")
        if pid and not principal.allows_patient(pid):
            continue
        if lifecycle.lifecycle_enabled_for(principal) and pid:
            try:
                lifecycle.assert_notification_delivery(principal, patient_id=pid)
            except PermissionError:
                continue
        filtered.append(n)
    return {"recipient_id": principal.actor_id, "notifications": filtered}