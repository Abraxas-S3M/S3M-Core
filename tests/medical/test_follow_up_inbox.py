"""Follow-up inbox and clinician obligation workflow tests (synthetic MEDX)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.medical.follow_up.clock import FixedClock
from src.medical.follow_up.errors import ClosureEvidenceError, IdempotencyConflictError
from src.medical.follow_up.models import (
    FindingRecord,
    FollowUpResult,
    ImpactKind,
    ImpactRecord,
    ObligationStatus,
)
from src.medical.follow_up.policy import FollowUpPolicy
from src.medical.follow_up.service import FollowUpInboxService, build_follow_up_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc))


@pytest.fixture
def service(clock: FixedClock) -> FollowUpInboxService:
    return build_follow_up_service(db_path=":memory:", clock=clock)


@pytest.fixture
def router(service: FollowUpInboxService) -> FollowUpWorkflowRouter:
    return FollowUpWorkflowRouter(service)


def _seed(router: FollowUpWorkflowRouter, *, patient: str = "patient-a", finding: str = "find-a") -> dict:
    out = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": finding,
            "patient_id": patient,
            "finding_type": "critical_lab",
            "conclusion": "Elevated troponin",
            "recommendation": "Repeat ECG",
            "revision": 1,
            "owner_id": "dr-incumbent",
        }
    )
    assert out["ok"] is True
    return out


def test_acknowledge_without_closure(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    ack = service.acknowledge(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        expected_revision=1,
        command_key="ack-1",
    )
    assert ack["status"] == ObligationStatus.OPEN.value
    assert ack["acknowledged_at"] is not None
    assert ack["closure_evidence"] is None


def test_transfer_before_and_after_acceptance(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    proposed = service.propose_transfer(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        proposed_owner_id="dr-recipient",
        expected_revision=1,
        command_key="xfer-1",
    )
    assert proposed["status"] == ObligationStatus.PENDING_TRANSFER.value
    assert proposed["accountable_owner_id"] == "dr-incumbent"
    accepted = service.accept_transfer(
        obligation_id=ob_id,
        actor_id="dr-recipient",
        role="clinician",
        expected_revision=2,
        command_key="xfer-accept-1",
    )
    assert accepted["status"] == ObligationStatus.OPEN.value
    assert accepted["accountable_owner_id"] == "dr-recipient"
    assert accepted["pending_transfer"] is None


def test_unauthorized_recipient(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    service.propose_transfer(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        proposed_owner_id="dr-recipient",
        expected_revision=1,
        command_key="xfer-2",
    )
    with pytest.raises(Exception):
        service.accept_transfer(
            obligation_id=ob_id,
            actor_id="dr-stranger",
            role="clinician",
            expected_revision=2,
            command_key="xfer-bad",
        )


def test_stale_expected_revision(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    with pytest.raises(Exception):
        service.acknowledge(
            obligation_id=ob_id,
            actor_id="dr-incumbent",
            expected_revision=99,
            command_key="ack-stale",
        )


def test_closure_evidence_wrong_patient(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    service.register_result(
        FollowUpResult(
            result_id="res-1",
            patient_id="other-patient",
            finding_id="find-a",
            result_version=1,
            kind="lab",
            summary="bad match",
        )
    )
    with pytest.raises(ClosureEvidenceError):
        service.record_result_review(
            obligation_id=ob_id,
            actor_id="dr-incumbent",
            result_id="res-1",
            result_version=1,
            review_id="rev-1",
            expected_revision=1,
            command_key="rev-wrong",
        )
    with pytest.raises(ClosureEvidenceError):
        service.close_obligation(
            obligation_id=ob_id,
            actor_id="dr-incumbent",
            result_id="res-1",
            result_version=1,
            review_id="rev-1",
            expected_revision=1,
            command_key="close-wrong",
        )


def test_successful_closure(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    service.register_result(
        FollowUpResult(
            result_id="res-ok",
            patient_id="patient-a",
            finding_id="find-a",
            result_version=1,
            kind="lab",
            summary="normal repeat troponin",
        )
    )
    service.record_result_arrival(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        result_id="res-ok",
        result_version=1,
        expected_revision=1,
        command_key="arrive-1",
    )
    service.record_result_review(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        result_id="res-ok",
        result_version=1,
        review_id="rev-ok",
        expected_revision=2,
        command_key="review-ok",
    )
    closed = service.close_obligation(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        result_id="res-ok",
        result_version=1,
        review_id="rev-ok",
        expected_revision=3,
        command_key="close-ok",
    )
    assert closed["status"] == ObligationStatus.CLOSED.value
    assert closed["closure_evidence"]["result_version"] == 1


def test_amendment_during_pending_transfer(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    service.propose_transfer(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        proposed_owner_id="dr-recipient",
        expected_revision=1,
        command_key="xfer-3",
    )
    router.dispatch(
        {
            "action": "record_impact",
            "impact_id": "impact-open-1",
            "finding_id": "find-a",
            "patient_id": "patient-a",
            "kind": ImpactKind.FINDING_CONCLUSION_AMENDED.value,
            "finding_revision": 2,
            "summary": "Amended threshold interpretation",
            "new_conclusion": "Borderline elevation",
        }
    )
    view = service.get_obligation(ob_id)
    assert view["status"] == ObligationStatus.PENDING_TRANSFER.value
    assert "impact-open-1" in view["linked_impact_ids"]
    assert view["accountable_owner_id"] == "dr-incumbent"


def test_amendment_replay_idempotent(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    _seed(router)
    payload = {
        "action": "record_impact",
        "impact_id": "impact-dup",
        "finding_id": "find-a",
        "patient_id": "patient-a",
        "kind": ImpactKind.FINDING_CONCLUSION_AMENDED.value,
        "finding_revision": 2,
        "summary": "Replay test",
        "new_conclusion": "Updated",
    }
    first = router.dispatch(payload)
    second = router.dispatch(payload)
    assert first["reconciled"] is True
    assert second["queued"] is False
    ob = service._repo.get_obligation_by_logical_key("patient-a", "find-a", service.policy.policy_id)
    assert ob is not None
    assert ob.linked_impact_ids.count("impact-dup") == 1


def test_correction_after_closure_reopens_with_kind(
    service: FollowUpInboxService, router: FollowUpWorkflowRouter
) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    service.register_result(
        FollowUpResult(
            result_id="res-close",
            patient_id="patient-a",
            finding_id="find-a",
            result_version=1,
            kind="lab",
            summary="initial normal",
        )
    )
    service.record_result_review(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        result_id="res-close",
        result_version=1,
        review_id="rev-close",
        expected_revision=1,
        command_key="review-close",
    )
    service.close_obligation(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        result_id="res-close",
        result_version=1,
        review_id="rev-close",
        expected_revision=2,
        command_key="close-final",
    )
    router.dispatch(
        {
            "action": "record_impact",
            "impact_id": "impact-correct",
            "finding_id": "find-a",
            "patient_id": "patient-a",
            "kind": ImpactKind.CLOSURE_RESULT_CORRECTED.value,
            "finding_revision": 1,
            "summary": "Corrected troponin — prior result invalid",
            "corrected_result_id": "res-close",
            "corrected_result_version": 1,
        }
    )
    reopened = service.get_obligation(ob_id)
    assert reopened["status"] == ObligationStatus.OPEN.value
    assert reopened["reopen_kind"] == "closure_invalidated"
    assert len(reopened["prior_closure_snapshots"]) == 1


def test_amendment_on_closed_reopens_recommendation_changed(
    service: FollowUpInboxService, router: FollowUpWorkflowRouter
) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    service.register_result(
        FollowUpResult(
            result_id="res-2",
            patient_id="patient-a",
            finding_id="find-a",
            result_version=1,
            kind="lab",
            summary="ok",
        )
    )
    service.record_result_review(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        result_id="res-2",
        result_version=1,
        review_id="rev-2",
        expected_revision=1,
        command_key="r2",
    )
    service.close_obligation(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        result_id="res-2",
        result_version=1,
        review_id="rev-2",
        expected_revision=2,
        command_key="c2",
    )
    router.dispatch(
        {
            "action": "record_impact",
            "impact_id": "impact-amend",
            "finding_id": "find-a",
            "patient_id": "patient-a",
            "kind": ImpactKind.FINDING_CONCLUSION_AMENDED.value,
            "finding_revision": 3,
            "summary": "Recommendation changed after panel review",
            "new_conclusion": "Confirmed NSTEMI pattern",
        }
    )
    view = service.get_obligation(ob_id)
    assert view["reopen_kind"] == "recommendation_changed"


def test_interrupt_and_retry_is_consistent(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    attempts = {"n": 0}

    def hook(phase: str, _obligation, _transition) -> None:
        if phase == "after_state":
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("simulated crash before commit")

    service.set_transaction_hook(hook)
    with pytest.raises(RuntimeError):
        service.acknowledge(
            obligation_id=ob_id,
            actor_id="dr-incumbent",
            expected_revision=1,
            command_key="ack-interrupt",
        )
    service.set_transaction_hook(None)
    replay = service.acknowledge(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        expected_revision=1,
        command_key="ack-interrupt",
    )
    assert replay["revision"] == 2
    history = replay["history"]
    ack_actions = [h for h in history if h["action"] == "acknowledge"]
    assert len(ack_actions) == 1


def test_idempotency_command_conflict(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    ob_id = seeded["obligation"]["obligation_id"]
    service.acknowledge(
        obligation_id=ob_id,
        actor_id="dr-incumbent",
        expected_revision=1,
        command_key="same-key",
    )
    with pytest.raises(IdempotencyConflictError):
        service.acknowledge(
            obligation_id=ob_id,
            actor_id="dr-incumbent",
            expected_revision=2,
            command_key="same-key",
        )


def test_overdue_flag(clock: FixedClock, router: FollowUpWorkflowRouter) -> None:
    seeded = _seed(router)
    clock.advance_seconds(int(timedelta(hours=100).total_seconds()))
    inbox = router.query_inbox({"viewer_id": "dr-incumbent", "role": "medx_demo", "overdue_only": True})
    assert inbox["totals"]["overdue"] >= 1
    assert seeded["obligation"]["obligation_id"] in {i["obligation_id"] for i in inbox["items"]}


def test_inbox_authorization_filter(service: FollowUpInboxService, router: FollowUpWorkflowRouter) -> None:
    _seed(router, patient="p1", finding="f1")
    router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": "f2",
            "patient_id": "p2",
            "finding_type": "imaging",
            "conclusion": "nodule",
            "owner_id": "dr-other",
        }
    )
    clinician_view = router.query_inbox({"viewer_id": "dr-incumbent", "role": "clinician"})
    assert clinician_view["totals"]["count"] == 1
    demo_view = router.query_inbox({"viewer_id": "auditor", "role": "medx_demo"})
    assert demo_view["totals"]["count"] == 2
