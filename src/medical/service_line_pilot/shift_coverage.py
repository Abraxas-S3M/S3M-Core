"""Shift coverage simulation via accountable-owner transfer on open obligations."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.follow_up.service import FollowUpInboxService


def exercise_shift_coverage(
    follow_up: FollowUpInboxService,
    *,
    obligation_id: str,
    incumbent_owner_id: str,
    covering_owner_id: str,
) -> Dict[str, Any]:
    """Mission: night/weekend coverage must transfer accountability without duplicating obligations."""
    ob = follow_up.get_obligation(obligation_id)
    revision = int(ob["revision"])
    proposed = follow_up.propose_transfer(
        obligation_id=obligation_id,
        actor_id=incumbent_owner_id,
        proposed_owner_id=covering_owner_id,
        expected_revision=revision,
        command_key="shift-coverage-propose",
    )
    accepted = follow_up.accept_transfer(
        obligation_id=obligation_id,
        actor_id=covering_owner_id,
        role="clinician",
        expected_revision=int(proposed["revision"]),
        command_key="shift-coverage-accept",
    )
    return {
        "incumbent_owner_id": incumbent_owner_id,
        "covering_owner_id": covering_owner_id,
        "accountable_after": accepted.get("accountable_owner_id"),
        "status": accepted.get("status"),
        "revision": accepted.get("revision"),
    }