"""Seed synthetic care-episode referral fixture within authorized scope."""

from __future__ import annotations

from typing import Any, Dict, Tuple

from src.medical.case.events import MedxEventType
from src.medical.case.store import MedxCaseStore
from src.medical.care_episode.referral.policy import CareEpisodeReferralPolicy
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter


def seed_referral_episode(
    *,
    router: FollowUpWorkflowRouter,
    case_store: MedxCaseStore,
    policy: CareEpisodeReferralPolicy,
) -> Dict[str, Any]:
    """Radiology-owned open follow-up obligation inside the referral fixture scope."""
    scope = policy.fixture_scope
    seeded = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": scope.finding_id,
            "patient_id": scope.patient_id,
            "finding_type": "imaging_follow_up",
            "conclusion": "SYNTHETIC — 8 mm pulmonary nodule requires specialist follow-up",
            "recommendation": "Refer to pulmonary clinic for surveillance planning",
            "revision": 1,
            "owner_id": scope.sending_owner_id,
        }
    )
    assert seeded["ok"] is True
    ob = seeded["obligation"]
    router.dispatch(
        {
            "action": "acknowledge",
            "obligation_id": ob["obligation_id"],
            "actor_id": scope.sending_owner_id,
            "expected_revision": 1,
            "command_key": "referral-seed-ack",
        }
    )
    router.dispatch(
        {
            "action": "register_result",
            "result_id": "result-referral-ct-1",
            "patient_id": scope.patient_id,
            "finding_id": scope.finding_id,
            "result_version": 1,
            "kind": "imaging",
            "summary": "SYNTHETIC — index CT documents 8 mm RUL nodule",
        }
    )
    router.dispatch(
        {
            "action": "result_arrival",
            "obligation_id": ob["obligation_id"],
            "actor_id": scope.sending_owner_id,
            "result_id": "result-referral-ct-1",
            "result_version": 1,
            "expected_revision": 2,
            "command_key": "referral-arrive",
        }
    )
    router.dispatch(
        {
            "action": "result_review",
            "obligation_id": ob["obligation_id"],
            "actor_id": scope.sending_owner_id,
            "result_id": "result-referral-ct-1",
            "result_version": 1,
            "review_id": "review-referral-1",
            "expected_revision": 3,
            "command_key": "referral-review",
        }
    )
    txn = case_store.commit_unit_of_work(
        scope.case_id,
        [
            (
                MedxEventType.CASE_OPENED,
                {"case_id": scope.case_id, "episode_id": scope.episode_id, "owner": scope.sending_owner_id},
                None,
            )
        ],
    )
    checkpoint = case_store.ensure_checkpoint(scope.case_id, txn.txn_serial, label="referral_workbench_ready")
    return {
        "episode_id": scope.episode_id,
        "case_id": scope.case_id,
        "checkpoint_id": checkpoint.checkpoint_id,
        "obligation_id": ob["obligation_id"],
        "finding_id": scope.finding_id,
        "patient_id": scope.patient_id,
        "accountable_owner_id": scope.sending_owner_id,
    }


def fixture_principals(policy: CareEpisodeReferralPolicy) -> Tuple[dict, dict]:
    """Minimal principal dicts for tests (not fixture-registry actors)."""
    scope = policy.fixture_scope
    sending = {
        "actor_id": scope.sending_owner_id,
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:assignment"],
        "patient_grants": [scope.patient_id],
        "source_grants": list(policy.sender_resolvable_namespaces) + ["*"],
    }
    receiving = {
        "actor_id": scope.receiving_owner_id,
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:assignment"],
        "patient_grants": [scope.patient_id],
        "source_grants": list(policy.receiver_resolvable_namespaces),
    }
    return sending, receiving