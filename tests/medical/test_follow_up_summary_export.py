"""MEDX clinician follow-up summary export — simulated hospital receiver rehearsal."""

from __future__ import annotations

from typing import Generator, Tuple

import pytest

from src.medical.case.events import MedxEventType
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCaseStore
from src.medical.follow_up.service import build_follow_up_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.follow_up_export.builder import canonical_digest
from src.medical.follow_up_export.contract import receiver_contract_record, verification_result
from src.medical.follow_up_export.destination import get_destination
from src.medical.follow_up_export.errors import ApprovalStaleError
from src.medical.follow_up_export.repository import FollowUpExportRepository
from src.medical.follow_up_export.service import FollowUpSummaryExportService
from src.medical.follow_up_export.simulated_receiver import ReceiverMode, SimulatedHospitalReceiver
from src.medical.patient_companion.follow_up_domain_models import (
    InformationRequest,
    InformationRequestStatus,
    PermittedResponseType,
)
from src.medical.patient_companion.repository import PatientCompanionRepository
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def export_stack(tmp_path) -> Generator[Tuple[FollowUpSummaryExportService, MedxWorkflowPrincipal, dict], None, None]:
    case_id = "case-export-demo"
    db = str(tmp_path / "follow_up.db")
    follow = build_follow_up_service(db_path=db)
    router = FollowUpWorkflowRouter(follow)
    seeded = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": "find-export-1",
            "patient_id": "patient-export-1",
            "finding_type": "imaging_follow_up",
            "conclusion": "SYNTHETIC — 8 mm nodule, stability review due",
            "recommendation": "Continue surveillance per guideline",
            "revision": 1,
            "owner_id": "dr-owner",
        }
    )
    assert seeded["ok"]
    ob_id = seeded["obligation"]["obligation_id"]
    router.dispatch(
        {
            "action": "register_result",
            "result_id": "result-ct-1",
            "patient_id": "patient-export-1",
            "finding_id": "find-export-1",
            "result_version": 1,
            "kind": "imaging",
            "summary": "Repeat CT unchanged",
        }
    )
    router.dispatch(
        {
            "action": "result_arrival",
            "obligation_id": ob_id,
            "actor_id": "dr-owner",
            "result_id": "result-ct-1",
            "result_version": 1,
            "expected_revision": 1,
            "command_key": "arrive-1",
        }
    )
    router.dispatch(
        {
            "action": "result_review",
            "obligation_id": ob_id,
            "actor_id": "dr-owner",
            "result_id": "result-ct-1",
            "result_version": 1,
            "review_id": "review-ct-1",
            "expected_revision": 2,
            "command_key": "rev-1",
        }
    )

    case_store = MedxCaseStore(":memory:")
    txn = case_store.commit_unit_of_work(
        case_id,
        [(MedxEventType.CASE_OPENED, {"case_id": case_id, "owner": "dr-owner"}, None)],
    )
    checkpoint = case_store.ensure_checkpoint(case_id, txn.txn_serial, label="workbench_current")

    companion = PatientCompanionRepository(db_path=db)
    companion.save_request(
        InformationRequest(
            request_id="req-unresolved-1",
            obligation_id=ob_id,
            patient_id="patient-export-1",
            purpose="Symptom clarity before handoff",
            permitted_response_type=PermittedResponseType.TEXT,
            issuing_actor_id="dr-owner",
            due_at="2026-12-20T00:00:00+00:00",
            version=1,
            patient_visible_wording="Any new cough or hemoptysis since last visit?",
            status=InformationRequestStatus.ACTIVE,
            created_at="2026-12-09T12:00:00+00:00",
            updated_at="2026-12-09T12:00:00+00:00",
        )
    )

    principal = MedxWorkflowPrincipal(
        actor_id="dr-owner",
        tenant_id="tenant-export-demo",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.ASSIGNMENT}),
        patient_grants=frozenset({"patient-export-1"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )
    receiver = SimulatedHospitalReceiver(contract_id="sim-hospital-follow-up-summary-v1")
    svc = FollowUpSummaryExportService(
        repository=FollowUpExportRepository(db_path=str(tmp_path / "export.db")),
        follow_up=follow,
        replay=MedxCaseReplayService(case_store),
        workflow_repo=None,
        receiver=receiver,
    )
    ctx = {
        "case_id": case_id,
        "checkpoint_id": checkpoint.checkpoint_id,
        "obligation_id": ob_id,
        "receiver": receiver,
    }
    yield svc, principal, ctx


def _draft_approve_send(
    svc: FollowUpSummaryExportService,
    principal: MedxWorkflowPrincipal,
    ctx: dict,
    *,
    client_request_id: str,
) -> dict:
    created = svc.create_draft(
        principal,
        case_id=ctx["case_id"],
        obligation_id=ctx["obligation_id"],
        recorded_unresolved_questions=["Confirm outside imaging availability"],
    )
    draft = created["draft"]
    approved = svc.approve_draft(
        principal,
        draft_id=draft["draft_id"],
        draft_version=draft["draft_version"],
        destination_id=draft["destination_id"],
        case_checkpoint_id=draft["case_checkpoint_id"],
        case_id=draft["case_id"],
    )
    sent = svc.send_approved_summary(
        principal,
        draft_id=draft["draft_id"],
        draft_version=draft["draft_version"],
        approval_id=approved["approval"]["approval_id"],
        client_request_id=client_request_id,
    )
    return {"created": created, "approved": approved, "sent": sent}


def test_preview_matches_receiver_digest(export_stack) -> None:
    svc, principal, ctx = export_stack
    created = svc.create_draft(
        principal,
        case_id=ctx["case_id"],
        obligation_id=ctx["obligation_id"],
    )
    draft_id = created["draft"]["draft_id"]
    preview = svc.preview_for_clinician(principal, draft_id=draft_id)
    assert preview["matches_draft_digest"] is True
    assert preview["receiver_payload"]["excluded_categories"] == [
        "automated_treatment_decisions",
        "medication_orders",
    ]
    assert "MedicationRequest" not in preview["receiver_payload"]["reviewed_finding_summary"]


def test_transport_accept_and_apply_confirmed(export_stack) -> None:
    svc, principal, ctx = export_stack
    ctx["receiver"].mode = ReceiverMode.ACCEPT_APPLY_CONFIRMED
    bundle = _draft_approve_send(svc, principal, ctx, client_request_id="req-accept-1")
    delivery = bundle["sent"]["delivery"]
    assert delivery["transport_outcome"] == "transport_accepted"
    assert delivery["apply_outcome"] == "apply_confirmed"
    assert delivery["state"] == "apply_confirmed"


def test_transport_rejection(export_stack) -> None:
    svc, principal, ctx = export_stack
    ctx["receiver"].mode = ReceiverMode.REJECT
    bundle = _draft_approve_send(svc, principal, ctx, client_request_id="req-reject-1")
    delivery = bundle["sent"]["delivery"]
    assert delivery["state"] == "transport_rejected"
    assert delivery["apply_outcome"] == "not_requested"


def test_transport_timeout(export_stack) -> None:
    svc, principal, ctx = export_stack
    ctx["receiver"].mode = ReceiverMode.TIMEOUT
    bundle = _draft_approve_send(svc, principal, ctx, client_request_id="req-timeout-1")
    assert bundle["sent"]["delivery"]["state"] == "transport_timeout"


def test_apply_unknown_after_accept_and_reconcile(export_stack) -> None:
    svc, principal, ctx = export_stack
    ctx["receiver"].mode = ReceiverMode.ACCEPT_APPLY_UNKNOWN
    bundle = _draft_approve_send(svc, principal, ctx, client_request_id="req-apply-unknown-1")
    delivery = bundle["sent"]["delivery"]
    assert delivery["state"] == "transport_accepted"
    assert delivery["apply_outcome"] == "apply_unknown"
    reconciled = svc.reconcile_delivery(principal, delivery_id=delivery["delivery_id"])
    assert reconciled["reconciled"] is True
    assert reconciled["delivery"]["apply_outcome"] == "apply_unknown"
    assert reconciled["detail"] == "status poll only — no resend performed"


def test_duplicate_client_request_id_no_second_delivery(export_stack) -> None:
    svc, principal, ctx = export_stack
    ctx["receiver"].mode = ReceiverMode.ACCEPT
    first = _draft_approve_send(svc, principal, ctx, client_request_id="req-dup-1")
    draft = first["created"]["draft"]
    approved = first["approved"]["approval"]
    replay = svc.send_approved_summary(
        principal,
        draft_id=draft["draft_id"],
        draft_version=draft["draft_version"],
        approval_id=approved["approval_id"],
        client_request_id="req-dup-1",
    )
    assert replay["idempotent_replay"] is True
    assert replay["delivery"]["delivery_id"] == first["sent"]["delivery"]["delivery_id"]


def test_source_change_invalidates_approval(export_stack) -> None:
    svc, principal, ctx = export_stack
    created = svc.create_draft(
        principal,
        case_id=ctx["case_id"],
        obligation_id=ctx["obligation_id"],
    )
    draft = created["draft"]
    approved = svc.approve_draft(
        principal,
        draft_id=draft["draft_id"],
        draft_version=draft["draft_version"],
        destination_id=draft["destination_id"],
        case_checkpoint_id=draft["case_checkpoint_id"],
        case_id=draft["case_id"],
    )
    svc._follow_up.acknowledge(  # noqa: SLF001 — simulate workbench change before send
        obligation_id=ctx["obligation_id"],
        actor_id="dr-owner",
        expected_revision=3,
        command_key="ack-pre-send",
    )
    with pytest.raises(ApprovalStaleError):
        svc.send_approved_summary(
            principal,
            draft_id=draft["draft_id"],
            draft_version=draft["draft_version"],
            approval_id=approved["approval"]["approval_id"],
            client_request_id="req-stale-1",
        )


def test_receiver_downtime(export_stack) -> None:
    svc, principal, ctx = export_stack
    ctx["receiver"].mode = ReceiverMode.DOWNTIME
    bundle = _draft_approve_send(svc, principal, ctx, client_request_id="req-down-1")
    assert bundle["sent"]["delivery"]["state"] == "receiver_down"


def test_grant_revocation_invalidates_before_send(export_stack, monkeypatch) -> None:
    svc, principal, ctx = export_stack
    created = svc.create_draft(
        principal,
        case_id=ctx["case_id"],
        obligation_id=ctx["obligation_id"],
    )
    draft = created["draft"]
    revoked_source = draft["source_versions"][0]["revision_id"]
    monkeypatch.setenv("S3M_MEDX_REVOKED_EVIDENCE_IDS", revoked_source)
    approved = svc.approve_draft(
        principal,
        draft_id=draft["draft_id"],
        draft_version=draft["draft_version"],
        destination_id=draft["destination_id"],
        case_checkpoint_id=draft["case_checkpoint_id"],
        case_id=draft["case_id"],
    )
    with pytest.raises(ApprovalStaleError):
        svc.send_approved_summary(
            principal,
            draft_id=draft["draft_id"],
            draft_version=draft["draft_version"],
            approval_id=approved["approval"]["approval_id"],
            client_request_id="req-revoke-1",
        )


def test_contract_and_verification_record(export_stack) -> None:
    svc, principal, ctx = export_stack
    dest = get_destination("site-synthetic-hospital-01")
    contract = receiver_contract_record(dest)
    assert contract["contract_id"] == "sim-hospital-follow-up-summary-v1"
    ctx["receiver"].mode = ReceiverMode.ACCEPT_APPLY_CONFIRMED
    bundle = _draft_approve_send(svc, principal, ctx, client_request_id="req-contract-1")
    preview = bundle["created"]["preview"]["receiver_payload"]
    record = verification_result(
        scenario="accepted_summary",
        passed=True,
        delivery_state=bundle["sent"]["delivery"]["state"],
        transport_outcome=bundle["sent"]["delivery"]["transport_outcome"],
        apply_outcome=bundle["sent"]["delivery"]["apply_outcome"],
        exported_fields=list(preview.keys()),
    )
    assert record["passed"] is True
    assert canonical_digest(preview) == bundle["sent"]["receiver_payload_digest"]
    del svc, ctx
