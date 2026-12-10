"""Deterministic team queue ordering with human-readable priority explanations."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, List, Sequence

from src.medical.follow_up.team_inbox.models import PendingReason, TeamWorkItem

# Lower rank sorts first — escalation and patient safety surface before routine due work.
_REASON_RANK = {
    PendingReason.ESCALATED: 0,
    PendingReason.UNASSIGNED: 1,
    PendingReason.OPEN_REFERRAL: 2,
    PendingReason.NEEDS_ACKNOWLEDGMENT: 3,
    PendingReason.AWAITING_PATIENT_RESPONSE: 4,
    PendingReason.PENDING_TRANSFER: 5,
    PendingReason.DUE_FOLLOW_UP: 6,
}

_URGENCY_RANK = {
    "overdue_escalation": 0,
    "due_now": 1,
    "routine_reminder": 2,
    None: 3,
}


def primary_reason(reasons: Sequence[PendingReason]) -> PendingReason:
    if not reasons:
        return PendingReason.DUE_FOLLOW_UP
    return min(reasons, key=lambda r: _REASON_RANK.get(r, 99))


def build_priority_explanation(
    *,
    reasons: Sequence[PendingReason],
    recorded_urgency: str | None,
    due_at: str,
    covering_actor_id: str,
) -> tuple[int, str]:
    primary = primary_reason(reasons)
    urgency_rank = _URGENCY_RANK.get(recorded_urgency, 3)
    reason_rank = _REASON_RANK.get(primary, 99)
    # Composite rank: urgency tier, reason tier, due time applied in sort key separately.
    rank = urgency_rank * 100 + reason_rank
    parts = [
        f"primary_pending_reason={primary.value}",
        f"recorded_urgency={recorded_urgency or 'none'}",
        f"due_at={due_at}",
        f"covering_actor={covering_actor_id}",
    ]
    if PendingReason.ESCALATED in reasons:
        parts.append("time_escalation_active_within_team")
    if recorded_urgency:
        parts.append("urgency_from_authorized_source_not_clinical_adjudication")
    return rank, "; ".join(parts)


def sort_work_items(items: Iterable[TeamWorkItem]) -> List[TeamWorkItem]:
    def sort_key(item: TeamWorkItem) -> tuple:
        due = datetime.fromisoformat(item.due_at.replace("Z", "+00:00"))
        return (item.priority_rank, due, item.obligation_id)

    return sorted(items, key=sort_key)