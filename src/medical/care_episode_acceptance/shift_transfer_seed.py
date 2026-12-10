"""Seed follow-up obligation with shift transfer for coordinator browser acceptance."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.care_episode_acceptance.constants import SYNTHETIC_OBLIGATION_SHIFT_ID
from src.medical.follow_up.service import build_follow_up_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter


def seed_shift_transfer_obligation(
    *,
    db_path: str,
    patient_id: str,
    obligation_id: str = SYNTHETIC_OBLIGATION_SHIFT_ID,
    finding_id: str = "find-care-episode-shift-001",
) -> Dict[str, Any]:
    """Create synthetic referral obligation owned by day-shift radiologist."""
    svc = build_follow_up_service(db_path=db_path)
    router = FollowUpWorkflowRouter(svc)
    seeded = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": finding_id,
            "patient_id": patient_id,
            "finding_type": "referral_follow_up",
            "conclusion": "SYNTHETIC — interval imaging referral pending night coordinator acceptance",
            "revision": 1,
            "recommendation": "Confirm ownership after incoming shift accepts transfer",
            "owner_id": "care-team-radiologist",
            "obligation_id": obligation_id,
        }
    )
    obligation = seeded.get("obligation") or {}
    return {
        "obligation_id": obligation.get("obligation_id"),
        "revision": obligation.get("revision"),
        "accountable_owner_id": obligation.get("accountable_owner_id"),
        "synthetic_label": "SYNTHETIC_SHIFT_TRANSFER_SEED",
    }