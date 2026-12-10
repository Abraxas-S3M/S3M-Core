"""Team grant and patient/source scope for department inbox views."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Protocol

from src.medical.follow_up.team_inbox.policy import DepartmentInboxPolicy


class ScopePrincipal(Protocol):
    actor_id: str
    tenant_id: str

    def allows_patient(self, patient_id: str) -> bool: ...
    def allows_source(self, source_id: str) -> bool: ...


def team_grant_active(policy: DepartmentInboxPolicy, *, actor_id: str, at: datetime) -> Optional[str]:
    instant = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    iso = instant.isoformat()
    for grant in policy.team_grants:
        if actor_id not in grant.subject_actor_ids:
            continue
        if iso < grant.effective_from:
            continue
        if iso >= grant.effective_until:
            continue
        return grant.grant_id
    return None


def filter_work_item_for_principal(
    item: Dict[str, Any],
    *,
    principal: ScopePrincipal,
    policy: DepartmentInboxPolicy,
    at: datetime,
) -> bool:
    if not principal.allows_patient(str(item.get("patient_id") or "")):
        return False
    source_id = str(item.get("source_id") or "")
    if source_id and not principal.allows_source(source_id):
        return False
    grant = team_grant_active(policy, actor_id=principal.actor_id, at=at)
    if grant is None:
        return False
    return True


def workload_counts(items: list[Dict[str, Any]]) -> Dict[str, int]:
    counts = {
        "total": len(items),
        "unassigned": 0,
        "open_referrals": 0,
        "due_follow_ups": 0,
        "awaiting_patient_responses": 0,
        "needs_acknowledgment": 0,
        "escalated": 0,
        "pending_transfer": 0,
        "overdue": 0,
    }
    now = datetime.now(timezone.utc)
    for item in items:
        reasons = item.get("pending_reasons") or []
        if "unassigned" in reasons:
            counts["unassigned"] += 1
        if "open_referral" in reasons:
            counts["open_referrals"] += 1
        if "due_follow_up" in reasons:
            counts["due_follow_ups"] += 1
        if "awaiting_patient_response" in reasons:
            counts["awaiting_patient_responses"] += 1
        if "needs_acknowledgment" in reasons:
            counts["needs_acknowledgment"] += 1
        if "escalated" in reasons:
            counts["escalated"] += 1
        if "pending_transfer" in reasons:
            counts["pending_transfer"] += 1
        due_raw = item.get("due_at")
        if due_raw:
            due = datetime.fromisoformat(str(due_raw).replace("Z", "+00:00"))
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            if due < now and item.get("obligation_status") != "closed":
                counts["overdue"] += 1
    return counts