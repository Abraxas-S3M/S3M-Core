"""HTTP boundary for department team inbox — grants evaluated before aggregates."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException

from src.medical.follow_up.team_inbox.errors import (
    ReferralError,
    TeamGrantError,
    UnauthorizedUrgencySourceError,
)
from src.medical.follow_up.team_inbox.service import FollowUpTeamInboxService
from src.medical.workflow.access import require_patient, require_source, reject_impersonation
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def team_inbox_for_principal(
    *,
    principal: MedxWorkflowPrincipal,
    service: FollowUpTeamInboxService,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    try:
        return service.team_inbox_for_principal(principal)
    except TeamGrantError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def process_team_escalations_for_worker(
    *,
    principal: MedxWorkflowPrincipal,
    service: FollowUpTeamInboxService,
    worker_id: str | None,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.ASSIGNMENT):
        raise HTTPException(status_code=403, detail="MEDX assignment capability required for worker resume")
    wid = (worker_id or "").strip() or principal.actor_id
    reject_impersonation(principal, wid)
    try:
        service._require_team_grant(principal.actor_id)  # noqa: SLF001
    except TeamGrantError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return service.process_due_escalations(worker_id=wid)


def record_team_urgency(
    *,
    principal: MedxWorkflowPrincipal,
    service: FollowUpTeamInboxService,
    obligation_id: str,
    source_id: str,
    urgency_label: str,
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    try:
        ob = service._follow_up.get_obligation(obligation_id)  # noqa: SLF001
    except Exception as exc:
        raise HTTPException(status_code=404, detail="obligation not found") from exc
    require_patient(principal, str(ob.get("patient_id") or ""))
    require_source(principal, source_id)
    try:
        return service.record_urgency(
            obligation_id=obligation_id,
            source_id=source_id,
            urgency_label=urgency_label,
            actor_id=principal.actor_id,
        )
    except UnauthorizedUrgencySourceError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc