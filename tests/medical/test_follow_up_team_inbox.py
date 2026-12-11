"""Department team inbox — coverage, escalation worker, referrals, and grant scope."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import FrozenSet, Optional
from uuid import uuid4

import pytest

from src.medical.follow_up.clock import FixedClock
from src.medical.follow_up.errors import StaleRevisionError
from src.medical.follow_up.models import FindingRecord, ObligationStatus
from src.medical.follow_up.team_inbox.coverage import resolve_covering_actor
from src.medical.follow_up.team_inbox.errors import TeamGrantError
from src.medical.follow_up.team_inbox.policy import DepartmentInboxPolicy
from src.medical.follow_up.team_inbox.service import build_follow_up_team_inbox_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter


@dataclass
class FakePrincipal:
    actor_id: str
    tenant_id: str = "synthetic-tenant-a"
    patient_grants: FrozenSet[str] = field(default_factory=lambda: frozenset({"*"}))
    source_grants: FrozenSet[str] = field(default_factory=lambda: frozenset({"*"}))

    def allows_patient(self, patient_id: str) -> bool:
        pid = (patient_id or "").strip()
        if not pid:
            return False
        if "*" in self.patient_grants or pid in self.patient_grants:
            return True
        for grant in self.patient_grants:
            if grant.endswith("*") and pid.startswith(grant[:-1]):
                return True
        return False

    def allows_source(self, source_id: str) -> bool:
        sid = (source_id or "").strip()
        if not sid:
            return False
        return "*" in self.source_grants or sid in self.source_grants


def _router_stack(clock: FixedClock):
    stack = build_follow_up_team_inbox_service(db_path=":memory:", clock=clock)
    router = FollowUpWorkflowRouter(stack._follow_up)  # noqa: SLF001
    return stack, router


def _seed_obligation(router: FollowUpWorkflowRouter, *, owner: str, patient: str = "patient-team-1") -> dict:
    finding_id = f"find-{uuid4().hex[:8]}"
    out = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": finding_id,
            "patient_id": patient,
            "finding_type": "nodule",
            "conclusion": "8mm RUL nodule",
            "recommendation": "3-month CT",
            "owner_id": owner,
        }
    )
    assert out["ok"]
    return out["obligation"]


def test_shift_handoff_preserves_accountable_owner() -> None:
    # Thursday 2026-12-10 10:00 ET — radiologist on shift
    clock = FixedClock(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))  # 10:00 EST
    stack, router = _router_stack(clock)
    policy = DepartmentInboxPolicy.load()
    ob = _seed_obligation(router, owner="care-team-coordinator")
    stack.enroll_obligation(obligation_id=ob["obligation_id"], source_id="synthetic-radiology-pacs")
    mid = resolve_covering_actor(policy, at=clock.now())
    assert mid["covering_actor_id"] == "care-team-radiologist"
    handoff = stack.record_coverage_handoff(actor_id="care-team-coordinator", obligation_id=ob["obligation_id"])
    assert handoff["accountable_owner_id"] == "care-team-coordinator"

    # After 17:00 local — fallback coordinator covers operations, not ownership
    clock.advance_seconds(8 * 3600)
    evening = resolve_covering_actor(policy, at=clock.now())
    assert evening["covering_actor_id"] == "care-team-coordinator"
    assert evening["resolution"] == "fallback_named"
    still = stack._follow_up._repo.get_obligation(ob["obligation_id"])  # noqa: SLF001
    assert still.accountable_owner_id == "care-team-coordinator"


def test_no_covering_reviewer_uses_named_fallback_on_holiday() -> None:
    policy = DepartmentInboxPolicy.load()
    christmas = datetime(2026, 12, 25, 14, 0, tzinfo=timezone.utc)
    cov = resolve_covering_actor(policy, at=christmas)
    assert cov["covering_actor_id"] == "care-team-coordinator"
    assert cov["resolution"] == "fallback_named"


def test_expired_team_grant_blocks_inbox() -> None:
    clock = FixedClock(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
    stack, _ = _router_stack(clock)
    principal = FakePrincipal(actor_id="care-team-revoked-imaging")
    with pytest.raises(TeamGrantError):
        stack.team_inbox_for_principal(principal)


def test_two_workers_one_effective_escalation_per_milestone() -> None:
    clock = FixedClock(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc))
    stack, router = _router_stack(clock)
    ob = _seed_obligation(router, owner="care-team-coordinator")
    stack.enroll_obligation(obligation_id=ob["obligation_id"], source_id="synthetic-radiology-pacs")
    clock.advance_seconds(3 * 24 * 3600)
    first = stack.process_due_escalations(worker_id="worker-a")
    second = stack.process_due_escalations(worker_id="worker-b")
    assert first["processed"] >= 1
    assert second["processed"] == 0
    transitions = stack._team_repo.list_transitions(ob["obligation_id"])  # noqa: SLF001
    escalations = [t for t in transitions if t.kind.value == "time_escalation"]
    assert len(escalations) == len(first["escalations"])


def test_simultaneous_transfer_and_escalation_keeps_accountable_owner() -> None:
    clock = FixedClock(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc))
    stack, router = _router_stack(clock)
    ob = _seed_obligation(router, owner="care-team-coordinator")
    oid = ob["obligation_id"]
    stack.enroll_obligation(obligation_id=oid, source_id="synthetic-radiology-pacs")
    rev = ob["revision"]
    router.dispatch(
        {
            "action": "propose_transfer",
            "obligation_id": oid,
            "actor_id": "care-team-coordinator",
            "proposed_owner_id": "care-team-radiologist",
            "expected_revision": rev,
            "command_key": "xfer-1",
        }
    )
    clock.advance_seconds(3 * 24 * 3600)
    stack.process_due_escalations(worker_id="worker-a")
    obligation = stack._follow_up._repo.get_obligation(oid)  # noqa: SLF001
    assert obligation.accountable_owner_id == "care-team-coordinator"
    assert obligation.status == ObligationStatus.PENDING_TRANSFER


def test_overdue_work_caught_up_after_restart() -> None:
    db = f"/tmp/medx-team-inbox-{uuid4().hex}.db"
    t0 = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    clock = FixedClock(t0)
    stack1 = build_follow_up_team_inbox_service(db_path=db, clock=clock)
    router = FollowUpWorkflowRouter(stack1._follow_up)  # noqa: SLF001
    ob = _seed_obligation(router, owner="care-team-coordinator")
    stack1.enroll_obligation(obligation_id=ob["obligation_id"], source_id="synthetic-radiology-pacs")

    clock2 = FixedClock(t0 + timedelta(days=5))
    stack2 = build_follow_up_team_inbox_service(db_path=db, clock=clock2)
    result = stack2.process_due_escalations(worker_id="resume-worker")
    assert result["processed"] >= 1
    meta = stack2._team_repo.get_meta(ob["obligation_id"])  # noqa: SLF001
    assert meta.get("last_escalation_milestone")


def test_open_referral_traceable_to_origin_owner() -> None:
    clock = FixedClock(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
    stack, router = _router_stack(clock)
    ob = _seed_obligation(router, owner="care-team-coordinator")
    stack.enroll_obligation(obligation_id=ob["obligation_id"], source_id="synthetic-radiology-pacs")
    opened = stack.open_referral(
        obligation_id=ob["obligation_id"],
        target_team_id="team-genetics-consult",
        opened_by_actor_id="care-team-coordinator",
    )
    covered = stack.cover_referral(
        referral_id=opened["referral_id"],
        covering_actor_id="care-team-genetics",
    )
    assert covered["origin_accountable_owner_id"] == "care-team-coordinator"
    assert covered["status"] == "covered"
    assert covered["covered_by_actor_id"] == "care-team-genetics"
    history_events = [h["event"] for h in covered["history"]]
    assert history_events == ["opened", "covered"]

    principal = FakePrincipal(actor_id="care-team-coordinator")
    inbox = stack.team_inbox_for_principal(principal)
    assert inbox["counts"]["total"] >= 1
    item = next(i for i in inbox["items"] if i["obligation_id"] == ob["obligation_id"])
    assert "due_follow_up" in item["pending_reasons"]
    assert item["priority_explanation"]
    assert item["accountable_owner_id"] == "care-team-coordinator"


def test_patient_grant_scopes_counts() -> None:
    clock = FixedClock(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
    stack, router = _router_stack(clock)
    ob1 = _seed_obligation(router, owner="care-team-coordinator", patient="patient-visible")
    ob2 = _seed_obligation(router, owner="care-team-coordinator", patient="patient-hidden")
    stack.enroll_obligation(obligation_id=ob1["obligation_id"], source_id="synthetic-radiology-pacs")
    stack.enroll_obligation(obligation_id=ob2["obligation_id"], source_id="synthetic-radiology-pacs")
    narrow = FakePrincipal(actor_id="care-team-coordinator", patient_grants=frozenset({"patient-visible"}))
    inbox = stack.team_inbox_for_principal(narrow)
    assert inbox["counts"]["total"] == 1
    assert inbox["items"][0]["patient_id"] == "patient-visible"


def test_queue_ordering_deterministic() -> None:
    clock = FixedClock(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
    stack, router = _router_stack(clock)
    ob_a = _seed_obligation(router, owner="outsider-not-on-team", patient="p-order-a")
    ob_b = _seed_obligation(router, owner="care-team-coordinator", patient="p-order-b")
    stack.enroll_obligation(obligation_id=ob_a["obligation_id"], source_id="synthetic-radiology-pacs")
    stack.enroll_obligation(obligation_id=ob_b["obligation_id"], source_id="synthetic-radiology-pacs")
    principal = FakePrincipal(actor_id="care-team-coordinator")
    inbox = stack.team_inbox_for_principal(principal)
    ids = [i["obligation_id"] for i in inbox["items"]]
    assert ids.index(ob_a["obligation_id"]) < ids.index(ob_b["obligation_id"])  # unassigned before assigned+ack
    item_a = next(i for i in inbox["items"] if i["obligation_id"] == ob_a["obligation_id"])
    assert "unassigned" in item_a["pending_reasons"]
    assert item_a["priority_explanation"]


def test_awaiting_patient_response_reason() -> None:
    clock = FixedClock(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
    pending_for: dict[str, Optional[str]] = {}

    def companion_lookup(obligation_id: str) -> Optional[str]:
        return pending_for.get(obligation_id)

    stack = build_follow_up_team_inbox_service(db_path=":memory:", clock=clock, companion_pending_for_obligation=companion_lookup)
    router = FollowUpWorkflowRouter(stack._follow_up)  # noqa: SLF001
    ob = _seed_obligation(router, owner="care-team-coordinator")
    stack.enroll_obligation(obligation_id=ob["obligation_id"], source_id="synthetic-radiology-pacs")
    pending_for[ob["obligation_id"]] = "req-abc"
    principal = FakePrincipal(actor_id="care-team-coordinator")
    inbox = stack.team_inbox_for_principal(principal)
    item = inbox["items"][0]
    assert "awaiting_patient_response" in item["pending_reasons"]
    assert item["companion_request_id"] == "req-abc"
    assert "due_at" in item
    assert item["why_open"]


def test_acknowledge_stays_open_with_team_inbox() -> None:
    clock = FixedClock(datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))
    stack, router = _router_stack(clock)
    ob = _seed_obligation(router, owner="care-team-coordinator")
    stack.enroll_obligation(obligation_id=ob["obligation_id"], source_id="synthetic-radiology-pacs")
    router.dispatch(
        {
            "action": "acknowledge",
            "obligation_id": ob["obligation_id"],
            "actor_id": "care-team-coordinator",
            "expected_revision": ob["revision"],
            "command_key": "ack-1",
        }
    )
    principal = FakePrincipal(actor_id="care-team-coordinator")
    inbox = stack.team_inbox_for_principal(principal)
    item = inbox["items"][0]
    assert "needs_acknowledgment" not in item["pending_reasons"]
