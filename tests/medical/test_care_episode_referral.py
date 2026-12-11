"""Closed-loop MEDX care-episode referral workflow (synthetic fixture scope)."""

from __future__ import annotations

from typing import Generator, Tuple

import pytest

from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCaseStore
from src.medical.care_episode.referral.errors import (
    ReferralConcurrentDecisionError,
    ReferralStaleSummaryError,
)
from src.medical.care_episode.referral.policy import CareEpisodeReferralPolicy
from src.medical.care_episode.referral.repository import CareEpisodeReferralRepository
from src.medical.care_episode.referral.service import CareEpisodeReferralService, principal_for_fixture
from src.medical.care_episode.referral.fixtures import seed_referral_episode
from src.medical.follow_up.service import build_follow_up_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.follow_up_export.repository import FollowUpExportRepository
from src.medical.follow_up_export.service import FollowUpSummaryExportService
from src.medical.follow_up_export.simulated_receiver import ReceiverMode, SimulatedHospitalReceiver
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def referral_stack(tmp_path) -> Generator[Tuple[CareEpisodeReferralService, dict, MedxWorkflowPrincipal, MedxWorkflowPrincipal], None, None]:
    policy = CareEpisodeReferralPolicy.load()
    db = str(tmp_path / "follow_up.db")
    follow = build_follow_up_service(db_path=db)
    router = FollowUpWorkflowRouter(follow)
    case_store = MedxCaseStore(":memory:")
    seeded = seed_referral_episode(router=router, case_store=case_store, policy=policy)
    receiver = SimulatedHospitalReceiver(contract_id="sim-hospital-follow-up-summary-v1")
    export = FollowUpSummaryExportService(
        repository=FollowUpExportRepository(db_path=str(tmp_path / "export.db")),
        follow_up=follow,
        replay=MedxCaseReplayService(case_store),
        workflow_repo=None,
        receiver=receiver,
    )
    svc = CareEpisodeReferralService(
        repository=CareEpisodeReferralRepository(db_path=str(tmp_path / "referral.db")),
        follow_up=follow,
        export=export,
        policy=policy,
    )
    sending = principal_for_fixture(policy.fixture_scope.sending_owner_id)
    receiving = principal_for_fixture(policy.fixture_scope.receiving_owner_id)
    ctx = {**seeded, "receiver": receiver}
    yield svc, ctx, sending, receiving


def _through_send(
    svc: CareEpisodeReferralService,
    ctx: dict,
    sending: MedxWorkflowPrincipal,
    *,
    client_request_id: str = "ref-send-1",
    defer_delivery_ack: bool = False,
) -> dict:
    prep = svc.prepare_referral(
        sending,
        obligation_id=ctx["obligation_id"],
        case_id=ctx["case_id"],
        case_checkpoint_id=ctx["checkpoint_id"],
        command_key="prep-1",
    )
    ref = prep["referral"]
    rev = ref["revision"]
    svc.approve_referral(sending, referral_id=ref["referral_id"], expected_revision=rev, command_key="appr-1")
    rev += 1
    sent = svc.send_referral(
        sending,
        referral_id=ref["referral_id"],
        expected_revision=rev,
        client_request_id=client_request_id,
        command_key="send-1",
        defer_delivery_ack=defer_delivery_ack,
    )
    return {"prep": prep, "sent": sent, "referral_id": ref["referral_id"]}


def test_e2e_export_approval_through_receiving_acceptance(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    ctx["receiver"].mode = ReceiverMode.ACCEPT_APPLY_CONFIRMED
    bundle = _through_send(svc, ctx, sending)
    ref_id = bundle["referral_id"]
    ref = bundle["sent"]["referral"]
    assert ref["accountable_team_id"] == svc.policy.fixture_scope.sending_team_actor
    assert bundle["sent"]["accountable_team_unchanged"] is True

    ob_rev = svc._follow_up.get_obligation(ctx["obligation_id"])["revision"]
    accepted = svc.accept_referral(
        receiving,
        referral_id=ref_id,
        expected_revision=ref["revision"],
        expected_obligation_revision=int(ob_rev),
        command_key="accept-1",
    )
    assert accepted["referral"]["state"] == "accepted"
    assert accepted["referral"]["accountable_team_id"] == svc.policy.fixture_scope.receiving_team_actor
    closed = svc.close_referral(
        receiving,
        referral_id=ref_id,
        expected_revision=accepted["referral"]["revision"],
        command_key="close-1",
    )
    assert closed["referral"]["state"] == "closed"
    timeline = svc.checkpoint_timeline(ref_id)
    types = [e["event_type"] for e in timeline["timeline"]]
    assert types == [
        "referral_prepared",
        "referral_approved",
        "delivery_acknowledged",
        "receiving_team_accepted",
        "closed",
    ]
    teams = [e["accountable_team_id"] for e in timeline["timeline"]]
    assert teams[0] == svc.policy.fixture_scope.sending_team_actor
    assert teams[-1] == svc.policy.fixture_scope.receiving_team_actor


def test_transport_ack_does_not_transfer_before_accept(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    bundle = _through_send(svc, ctx, sending, defer_delivery_ack=True)
    ref = bundle["sent"]["referral"]
    assert ref["delivery_acknowledged"] is False
    assert ref["accountable_owner_id"] == svc.policy.fixture_scope.sending_owner_id
    ack = svc.acknowledge_delivery(
        sending,
        referral_id=bundle["referral_id"],
        expected_revision=ref["revision"],
        command_key="ack-late",
    )
    assert ack["accountable_team_unchanged"] is True
    assert ack["referral"]["accountable_owner_id"] == svc.policy.fixture_scope.sending_owner_id


def test_out_of_order_transport_receipt_after_acceptance(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    bundle = _through_send(svc, ctx, sending, defer_delivery_ack=True)
    ref_id = bundle["referral_id"]
    ref = bundle["sent"]["referral"]
    ob_rev = svc._follow_up.get_obligation(ctx["obligation_id"])["revision"]
    accepted = svc.accept_referral(
        receiving,
        referral_id=ref_id,
        expected_revision=ref["revision"],
        expected_obligation_revision=int(ob_rev),
        command_key="accept-early",
    )
    assert accepted["referral"]["accountable_team_id"] == svc.policy.fixture_scope.receiving_team_actor
    late_ack = svc.acknowledge_delivery(
        sending,
        referral_id=ref_id,
        expected_revision=accepted["referral"]["revision"],
        command_key="ack-after-accept",
    )
    assert late_ack["referral"]["accountable_team_id"] == svc.policy.fixture_scope.receiving_team_actor


def test_declined_referral(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    prep = svc.prepare_referral(
        sending,
        obligation_id=ctx["obligation_id"],
        case_id=ctx["case_id"],
        case_checkpoint_id=ctx["checkpoint_id"],
        command_key="prep-decline",
    )
    ref = prep["referral"]
    approved = svc.approve_referral(
        sending, referral_id=ref["referral_id"], expected_revision=ref["revision"], command_key="appr-d"
    )
    ob_rev = svc._follow_up.get_obligation(ctx["obligation_id"])["revision"]
    declined = svc.decline_referral(
        receiving,
        referral_id=ref["referral_id"],
        expected_revision=approved["referral"]["revision"],
        expected_obligation_revision=int(ob_rev),
        reason="Patient receives pulmonary care elsewhere",
        command_key="decline-1",
    )
    assert declined["referral"]["state"] == "declined"
    assert declined["referral"]["accountable_owner_id"] == svc.policy.fixture_scope.sending_owner_id


def test_failed_delivery_retry(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    ctx["receiver"].mode = ReceiverMode.REJECT
    bundle = _through_send(svc, ctx, sending, client_request_id="fail-1")
    ref = bundle["sent"]["referral"]
    assert ref["state"] == "approved"
    assert bundle["sent"]["delivery"]["state"] == "transport_rejected"
    ctx["receiver"].mode = ReceiverMode.ACCEPT
    resend = svc.send_referral(
        sending,
        referral_id=bundle["referral_id"],
        expected_revision=ref["revision"],
        client_request_id="fail-retry-1",
        command_key="send-retry",
    )
    assert resend["referral"]["state"] == "pending_receiving_acceptance"


def test_concurrent_accept_decisions(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    bundle = _through_send(svc, ctx, sending)
    ref_id = bundle["referral_id"]
    ref = bundle["sent"]["referral"]
    ob_rev = int(svc._follow_up.get_obligation(ctx["obligation_id"])["revision"])
    svc.accept_referral(
        receiving,
        referral_id=ref_id,
        expected_revision=ref["revision"],
        expected_obligation_revision=ob_rev,
        command_key="accept-a",
    )
    with pytest.raises(ReferralConcurrentDecisionError):
        svc.accept_referral(
            receiving,
            referral_id=ref_id,
            expected_revision=ref["revision"],
            expected_obligation_revision=ob_rev,
            command_key="accept-b",
        )


def test_stale_summary_blocks_send_until_refresh(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    prep = svc.prepare_referral(
        sending,
        obligation_id=ctx["obligation_id"],
        case_id=ctx["case_id"],
        case_checkpoint_id=ctx["checkpoint_id"],
        command_key="prep-stale",
    )
    ref_id = prep["referral"]["referral_id"]
    rev = prep["referral"]["revision"]
    svc.approve_referral(sending, referral_id=ref_id, expected_revision=rev, command_key="appr-stale")
    rev += 1
    stale = svc.mark_summary_stale_after_source_change(
        referral_id=ref_id,
        impact_id="impact-referral-amend",
        finding_revision=2,
        summary="Amended nodule measurement",
        new_conclusion="9 mm nodule — measurement corrected",
    )
    rev = stale["referral"]["revision"]
    with pytest.raises(ReferralStaleSummaryError):
        svc.send_referral(
            sending,
            referral_id=ref_id,
            expected_revision=rev,
            client_request_id="stale-send",
            command_key="send-stale",
        )
    refreshed = svc.refresh_summary_after_review(
        sending, referral_id=ref_id, expected_revision=rev, command_key="refresh-1"
    )
    assert refreshed["refreshed"] is True
    new_rev = refreshed["referral"]["revision"]
    svc.approve_referral(sending, referral_id=ref_id, expected_revision=new_rev, command_key="appr-2")
    sent = svc.send_referral(
        sending,
        referral_id=ref_id,
        expected_revision=new_rev + 1,
        client_request_id="stale-send-ok",
        command_key="send-ok",
    )
    assert sent["referral"]["state"] == "pending_receiving_acceptance"


def test_withdrawal_before_accept(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    prep = svc.prepare_referral(
        sending,
        obligation_id=ctx["obligation_id"],
        case_id=ctx["case_id"],
        case_checkpoint_id=ctx["checkpoint_id"],
        command_key="prep-withdraw",
    )
    ref = prep["referral"]
    ob_rev = int(svc._follow_up.get_obligation(ctx["obligation_id"])["revision"])
    withdrawn = svc.withdraw_referral(
        sending,
        referral_id=ref["referral_id"],
        expected_revision=ref["revision"],
        expected_obligation_revision=ob_rev,
        command_key="withdraw-1",
    )
    assert withdrawn["referral"]["state"] == "withdrawn"


def test_repeat_submission_after_repository_restart(tmp_path) -> None:
    policy = CareEpisodeReferralPolicy.load()
    db = str(tmp_path / "follow_up.db")
    referral_db = str(tmp_path / "referral.db")
    export_db = str(tmp_path / "export.db")
    follow = build_follow_up_service(db_path=db)
    router = FollowUpWorkflowRouter(follow)
    case_store = MedxCaseStore(":memory:")
    seeded = seed_referral_episode(router=router, case_store=case_store, policy=policy)
    receiver = SimulatedHospitalReceiver(contract_id="sim-hospital-follow-up-summary-v1")
    sending = principal_for_fixture(policy.fixture_scope.sending_owner_id)

    def _build_svc() -> CareEpisodeReferralService:
        export = FollowUpSummaryExportService(
            repository=FollowUpExportRepository(db_path=export_db),
            follow_up=follow,
            replay=MedxCaseReplayService(case_store),
            workflow_repo=None,
            receiver=receiver,
        )
        return CareEpisodeReferralService(
            repository=CareEpisodeReferralRepository(db_path=referral_db),
            follow_up=follow,
            export=export,
            policy=policy,
        )

    svc = _build_svc()
    bundle = _through_send(svc, seeded, sending, client_request_id="restart-dup")
    svc2 = _build_svc()
    ref = svc2._repo.get_referral(bundle["referral_id"])
    replay = svc2._export.send_approved_summary(
        sending,
        draft_id=ref.export_draft_id,
        draft_version=ref.export_draft_version,
        approval_id=ref.export_approval_id or "",
        client_request_id="restart-dup",
    )
    assert replay.get("idempotent_replay") is True


def test_scoped_previews_for_receiving_team(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    prep = svc.prepare_referral(
        sending,
        obligation_id=ctx["obligation_id"],
        case_id=ctx["case_id"],
        case_checkpoint_id=ctx["checkpoint_id"],
        command_key="prep-preview",
    )
    ref_id = prep["referral"]["referral_id"]
    sender_view = svc.preview(sending, referral_id=ref_id, audience="sending")
    recv_view = svc.preview(receiving, referral_id=ref_id, audience="receiving")
    assert sender_view["resolved_link_count"] >= recv_view["resolved_link_count"]
    assert recv_view["preview"]["audience"] == "receiving"


def test_change_brief_after_acceptance_preserves_handoff(referral_stack) -> None:
    svc, ctx, sending, receiving = referral_stack
    bundle = _through_send(svc, ctx, sending)
    ref_id = bundle["referral_id"]
    ref = bundle["sent"]["referral"]
    ob_rev = int(svc._follow_up.get_obligation(ctx["obligation_id"])["revision"])
    accepted = svc.accept_referral(
        receiving,
        referral_id=ref_id,
        expected_revision=ref["revision"],
        expected_obligation_revision=ob_rev,
        command_key="accept-cb",
    )
    prior_digest = accepted["referral"]["accepted_handoff_digest"]
    svc.mark_summary_stale_after_source_change(
        referral_id=ref_id,
        impact_id="impact-post-accept",
        finding_revision=3,
        summary="Post-acceptance correction",
        new_conclusion="Clarified stability language",
    )
    brief = svc.change_brief_view_after_acceptance(sending, referral_id=ref_id)
    assert brief["preserved_prior_handoff"] is True
    assert brief["accepted_handoff_digest"] == prior_digest
    assert brief["change_brief"]["linked_impacts"]
