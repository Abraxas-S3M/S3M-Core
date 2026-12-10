"""Draft → approve → export workflow for clinician-authored MEDX follow-up summaries."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.service import get_medx_case_replay_service
from src.medical.follow_up.service import FollowUpInboxService, get_follow_up_inbox_service
from src.medical.follow_up_export.authz import build_authorized_document, filter_source_versions_for_principal
from src.medical.follow_up_export.builder import (
    FollowUpSummaryDraftBuilder,
    build_receiver_preview,
    canonical_digest,
    resolve_current_checkpoint,
)
from src.medical.follow_up_export.constants import DEFAULT_DESTINATION_ID
from src.medical.follow_up_export.destination import get_destination
from src.medical.follow_up_export.errors import (
    ApprovalInvalidError,
    ApprovalStaleError,
    DeliveryNotFoundError,
    DraftNotFoundError,
    FollowUpExportError,
    IdempotencyConflictError,
    ReceiverError,
    UnauthorizedExportError,
)
from src.medical.follow_up_export.models import (
    ApplyOutcome,
    DeliveryState,
    DraftState,
    FollowUpSummaryDraft,
    SourceBinding,
    SummaryDeliveryRecord,
    SummaryExportApproval,
    TransportOutcome,
)
from src.medical.follow_up_export.repository import FollowUpExportRepository
from src.medical.follow_up_export.simulated_receiver import ReceiverMode, SimulatedHospitalReceiver
from src.medical.pet.service import get_profile_store
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.repository import WorkflowRepository


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FollowUpSummaryExportService:
    def __init__(
        self,
        *,
        repository: FollowUpExportRepository,
        follow_up: FollowUpInboxService,
        replay: MedxCaseReplayService,
        workflow_repo: Optional[WorkflowRepository] = None,
        receiver: Optional[SimulatedHospitalReceiver] = None,
    ) -> None:
        self._repo = repository
        self._follow_up = follow_up
        self._replay = replay
        self._workflow_repo = workflow_repo
        self._receiver = receiver
        self._builder = FollowUpSummaryDraftBuilder(
            follow_up=follow_up,
            replay=replay,
            workflow_repo=workflow_repo,
        )

    def _receiver_for_destination(self, destination_id: str) -> SimulatedHospitalReceiver:
        if self._receiver is not None:
            return self._receiver
        dest = get_destination(destination_id)
        return SimulatedHospitalReceiver(
            contract_id=dest.receiver_contract_id,
            max_body_bytes=dest.max_body_bytes,
        )

    def create_draft(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        case_id: str,
        obligation_id: str,
        destination_id: str = DEFAULT_DESTINATION_ID,
        workflow_finding_id: Optional[str] = None,
        checkpoint_id: Optional[str] = None,
        recorded_unresolved_questions: Optional[List[str]] = None,
        refresh_draft_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not principal.has_capability(MedxCapability.REVIEW):
            raise UnauthorizedExportError("medx:review required to author export draft")
        destination = get_destination(destination_id)
        prior_version = 0
        if refresh_draft_id:
            try:
                prior = self._repo.get_draft(refresh_draft_id)
                prior_version = prior.draft_version
                if prior.tenant_id != principal.tenant_id:
                    raise UnauthorizedExportError("tenant mismatch")
            except KeyError as exc:
                raise DraftNotFoundError(str(exc)) from exc
        draft = self._builder.create_draft(
            principal,
            case_id=case_id,
            obligation_id=obligation_id,
            destination=destination,
            workflow_finding_id=workflow_finding_id,
            checkpoint_id=checkpoint_id,
            recorded_unresolved_questions=recorded_unresolved_questions,
            prior_draft_id=refresh_draft_id,
            prior_version=prior_version,
        )
        self._repo.save_draft(draft)
        preview = self.preview_for_clinician(principal, draft_id=draft.draft_id, version=draft.draft_version)
        return {"draft": draft.to_dict(), "preview": preview}

    def preview_for_clinician(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        draft_id: str,
        version: Optional[int] = None,
    ) -> Dict[str, Any]:
        draft = self._load_draft(draft_id, version=version, principal=principal)
        destination = get_destination(draft.destination_id)
        receiver_body = build_receiver_preview(principal, draft=draft, destination=destination, finding_meta=None)
        withheld: List[str] = []
        _, w = filter_source_versions_for_principal(principal, draft.source_versions)
        withheld.extend(w)
        return {
            "receiver_payload": receiver_body,
            "receiver_payload_digest": canonical_digest(receiver_body),
            "matches_draft_digest": draft.receiver_preview_digest == canonical_digest(receiver_body),
            "authorization_withheld": withheld,
            "synthetic_label": receiver_body.get("synthetic_label"),
        }

    def approve_draft(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        draft_id: str,
        draft_version: int,
        destination_id: str,
        case_checkpoint_id: str,
        case_id: str,
    ) -> Dict[str, Any]:
        if not principal.has_capability(MedxCapability.REVIEW):
            raise UnauthorizedExportError("medx:review required to approve export")
        draft = self._load_draft(draft_id, version=draft_version, principal=principal)
        if draft.state in {DraftState.INVALIDATED, DraftState.SENT}:
            raise ApprovalInvalidError(f"draft state {draft.state.value} cannot be approved")
        if draft.destination_id != destination_id:
            raise ApprovalInvalidError("destination mismatch")
        if draft.case_id != case_id or draft.case_checkpoint_id != case_checkpoint_id:
            raise ApprovalInvalidError("case checkpoint binding mismatch")
        obligation = self._follow_up.get_obligation(draft.obligation_id)
        if str(obligation["accountable_owner_id"]) != principal.actor_id:
            raise UnauthorizedExportError("only accountable owner may approve export")

        binding = draft.source_binding
        if binding is None:
            raise ApprovalInvalidError("draft missing source binding")
        approval = SummaryExportApproval(
            approval_id=str(uuid4()),
            draft_id=draft.draft_id,
            draft_version=draft.draft_version,
            destination_id=destination_id,
            case_checkpoint_id=case_checkpoint_id,
            case_id=case_id,
            actor_id=principal.actor_id,
            approved_at=_utc_now(),
            source_binding=binding,
        )
        self._repo.save_approval(approval)
        draft.state = DraftState.APPROVED
        draft.updated_at = _utc_now()
        self._repo.save_draft(draft)
        return {"approval": approval.to_dict(), "draft": draft.to_dict()}

    def _load_draft(
        self,
        draft_id: str,
        *,
        version: Optional[int],
        principal: MedxWorkflowPrincipal,
    ) -> FollowUpSummaryDraft:
        try:
            draft = self._repo.get_draft(draft_id, version=version)
        except KeyError as exc:
            raise DraftNotFoundError(str(exc)) from exc
        if draft.tenant_id != principal.tenant_id:
            raise UnauthorizedExportError("tenant mismatch")
        return draft

    def _current_binding(
        self,
        principal: MedxWorkflowPrincipal,
        draft: FollowUpSummaryDraft,
    ) -> SourceBinding:
        checkpoint = resolve_current_checkpoint(
            self._replay,
            case_id=draft.case_id,
            checkpoint_id=draft.case_checkpoint_id,
        )
        obligation = self._follow_up.get_obligation(draft.obligation_id)
        finding_revision = draft.source_binding.finding_revision if draft.source_binding else 0
        workflow_revision_id = draft.source_binding.workflow_finding_revision_id if draft.source_binding else None
        follow_finding = self._follow_up._repo.get_finding(draft.finding_id)  # noqa: SLF001
        if follow_finding is not None:
            finding_revision = int(follow_finding.revision)
        elif self._workflow_repo is not None:
            try:
                detail = self._workflow_repo.latest_finding_revision(
                    tenant_id=principal.tenant_id,
                    finding_id=draft.finding_id,
                )
                finding_revision = int(detail["revision_number"])
                workflow_revision_id = str(detail["revision_id"])
            except Exception:
                pass
        visible, withheld = filter_source_versions_for_principal(principal, draft.source_versions)
        digest = canonical_digest({"sources": visible, "withheld": withheld})
        return SourceBinding(
            obligation_revision=int(obligation["revision"]),
            finding_revision=finding_revision,
            workflow_finding_revision_id=workflow_revision_id,
            case_checkpoint_id=checkpoint.checkpoint_id,
            case_txn_serial=int(checkpoint.txn_serial),
            source_versions_digest=digest,
        )

    def _ensure_approval_valid(
        self,
        principal: MedxWorkflowPrincipal,
        approval: SummaryExportApproval,
        draft: FollowUpSummaryDraft,
    ) -> None:
        if approval.invalidated:
            raise ApprovalStaleError(approval.invalidation_reason or "approval invalidated")
        if approval.draft_version != draft.draft_version:
            raise ApprovalStaleError("draft version changed since approval")
        if approval.actor_id != principal.actor_id and not principal.has_capability(MedxCapability.ASSIGNMENT):
            raise UnauthorizedExportError("sender must be approving actor or assignment operator")
        current = self._current_binding(principal, draft)
        bound = approval.source_binding
        mismatch: List[str] = []
        if current.obligation_revision != bound.obligation_revision:
            mismatch.append("obligation_revision")
        if current.finding_revision != bound.finding_revision:
            mismatch.append("finding_revision")
        if current.source_versions_digest != bound.source_versions_digest:
            mismatch.append("source_versions_or_access")
        if current.case_checkpoint_id != bound.case_checkpoint_id:
            mismatch.append("case_checkpoint")
        if mismatch:
            reason = f"source binding drift: {', '.join(mismatch)}"
            self._repo.invalidate_approval(approval.approval_id, reason=reason)
            draft.state = DraftState.INVALIDATED
            draft.invalidation_reason = reason
            draft.updated_at = _utc_now()
            self._repo.save_draft(draft)
            raise ApprovalStaleError(reason)

    def send_approved_summary(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        draft_id: str,
        draft_version: int,
        approval_id: str,
        client_request_id: str,
    ) -> Dict[str, Any]:
        existing = self._repo.get_delivery_by_client_request(client_request_id)
        if existing is not None:
            return {
                "delivery": existing.to_dict(),
                "idempotent_replay": True,
                "detail": "duplicate client_request_id — no second transport",
            }

        draft = self._load_draft(draft_id, version=draft_version, principal=principal)
        try:
            approval = self._repo.get_approval(approval_id)
        except KeyError as exc:
            raise ApprovalInvalidError(str(exc)) from exc
        if approval.draft_id != draft_id:
            raise ApprovalInvalidError("approval does not match draft")
        self._ensure_approval_valid(principal, approval, draft)

        destination = get_destination(draft.destination_id)
        preview = build_receiver_preview(principal, draft=draft, destination=destination, finding_meta=None)
        payload_digest = canonical_digest(preview)
        preview["_digest"] = payload_digest

        receiver = self._receiver_for_destination(draft.destination_id)
        ack = receiver.post_summary(preview)
        now = _utc_now()
        transport = str(ack.get("transport") or "rejected")
        delivery_id = str(uuid4())

        if transport == "accepted":
            record = SummaryDeliveryRecord(
                delivery_id=delivery_id,
                client_request_id=client_request_id,
                draft_id=draft.draft_id,
                draft_version=draft.draft_version,
                approval_id=approval_id,
                destination_id=draft.destination_id,
                tenant_id=draft.tenant_id,
                state=DeliveryState.TRANSPORT_ACCEPTED,
                transport_outcome=TransportOutcome.ACCEPTED,
                apply_outcome=ApplyOutcome.UNKNOWN,
                receiver_message_id=str(ack.get("receiver_message_id")),
                created_at=now,
                updated_at=now,
                payload_digest=payload_digest,
                receiver_ack=ack,
                detail={"operator_note": "transport acceptance is not chart application"},
            )
            query = receiver.query_apply_status(record.receiver_message_id or "")
            if query.get("apply") == "confirmed":
                record.apply_outcome = ApplyOutcome.CONFIRMED
                record.state = DeliveryState.APPLY_CONFIRMED
                record.apply_ack = query
        elif transport == "timeout":
            record = SummaryDeliveryRecord(
                delivery_id=delivery_id,
                client_request_id=client_request_id,
                draft_id=draft.draft_id,
                draft_version=draft.draft_version,
                approval_id=approval_id,
                destination_id=draft.destination_id,
                tenant_id=draft.tenant_id,
                state=DeliveryState.TRANSPORT_TIMEOUT,
                transport_outcome=TransportOutcome.TIMEOUT,
                apply_outcome=ApplyOutcome.NOT_REQUESTED,
                receiver_message_id=None,
                created_at=now,
                updated_at=now,
                payload_digest=payload_digest,
                receiver_ack=ack,
            )
        elif transport == "unavailable":
            record = SummaryDeliveryRecord(
                delivery_id=delivery_id,
                client_request_id=client_request_id,
                draft_id=draft.draft_id,
                draft_version=draft.draft_version,
                approval_id=approval_id,
                destination_id=draft.destination_id,
                tenant_id=draft.tenant_id,
                state=DeliveryState.RECEIVER_DOWN,
                transport_outcome=TransportOutcome.UNAVAILABLE,
                apply_outcome=ApplyOutcome.NOT_REQUESTED,
                receiver_message_id=None,
                created_at=now,
                updated_at=now,
                payload_digest=payload_digest,
                receiver_ack=ack,
            )
        else:
            record = SummaryDeliveryRecord(
                delivery_id=delivery_id,
                client_request_id=client_request_id,
                draft_id=draft.draft_id,
                draft_version=draft.draft_version,
                approval_id=approval_id,
                destination_id=draft.destination_id,
                tenant_id=draft.tenant_id,
                state=DeliveryState.TRANSPORT_REJECTED,
                transport_outcome=TransportOutcome.REJECTED,
                apply_outcome=ApplyOutcome.NOT_REQUESTED,
                receiver_message_id=None,
                created_at=now,
                updated_at=now,
                payload_digest=payload_digest,
                receiver_ack=ack,
            )

        self._repo.save_delivery(record)
        if record.state == DeliveryState.TRANSPORT_ACCEPTED:
            draft.state = DraftState.SENT
            draft.updated_at = now
            self._repo.save_draft(draft)
        return {"delivery": record.to_dict(), "receiver_payload_digest": payload_digest}

    def reconcile_delivery(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        delivery_id: str,
    ) -> Dict[str, Any]:
        if not principal.has_capability(MedxCapability.ASSIGNMENT):
            raise UnauthorizedExportError("assignment capability required for delivery reconciliation")
        try:
            record = self._repo.get_delivery(delivery_id)
        except KeyError as exc:
            raise DeliveryNotFoundError(str(exc)) from exc
        if record.tenant_id != principal.tenant_id:
            raise UnauthorizedExportError("tenant mismatch")
        if record.transport_outcome != TransportOutcome.ACCEPTED:
            return {
                "delivery": record.to_dict(),
                "reconciled": False,
                "detail": "reconciliation applies only after transport acceptance",
            }
        receiver = self._receiver_for_destination(record.destination_id)
        if not record.receiver_message_id:
            return {"delivery": record.to_dict(), "reconciled": False, "detail": "no receiver message id"}
        query = receiver.query_apply_status(record.receiver_message_id)
        record.updated_at = _utc_now()
        record.apply_ack = query
        if query.get("apply") == "confirmed":
            record.apply_outcome = ApplyOutcome.CONFIRMED
            record.state = DeliveryState.APPLY_CONFIRMED
        else:
            record.apply_outcome = ApplyOutcome.UNKNOWN
            record.state = DeliveryState.APPLY_UNKNOWN
        self._repo.save_delivery(record)
        return {
            "delivery": record.to_dict(),
            "reconciled": True,
            "detail": "status poll only — no resend performed",
        }

    def get_delivery(self, principal: MedxWorkflowPrincipal, *, delivery_id: str) -> Dict[str, Any]:
        try:
            record = self._repo.get_delivery(delivery_id)
        except KeyError as exc:
            raise DeliveryNotFoundError(str(exc)) from exc
        if record.tenant_id != principal.tenant_id:
            raise UnauthorizedExportError("tenant mismatch")
        return record.to_dict()


def _export_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_FOLLOW_UP_EXPORT_DB") or "").strip()
    if override:
        return override
    follow = (os.environ.get("S3M_MEDX_FOLLOW_UP_DB") or "").strip()
    if follow:
        p = Path(follow)
        return str(p.with_name(p.stem + "_export" + p.suffix))
    path = Path("data/medical/follow_up_summary_export.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


@lru_cache(maxsize=1)
def get_follow_up_summary_export_service() -> FollowUpSummaryExportService:
    follow_up = get_follow_up_inbox_service()
    profile = get_profile_store()
    workflow_repo = WorkflowRepository(profile)
    return FollowUpSummaryExportService(
        repository=FollowUpExportRepository(db_path=_export_db_path()),
        follow_up=follow_up,
        replay=get_medx_case_replay_service(),
        workflow_repo=workflow_repo,
    )


def clear_follow_up_summary_export_cache() -> None:
    get_follow_up_summary_export_service.cache_clear()  # type: ignore[attr-defined]