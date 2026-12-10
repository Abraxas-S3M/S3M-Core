"""Closed-loop MEDX care-episode referral — export, transport, and inbox transfer."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.care_episode.referral.errors import (
    ReferralConcurrentDecisionError,
    ReferralIdempotencyConflictError,
    ReferralNotFoundError,
    ReferralScopeError,
    ReferralStaleSummaryError,
    ReferralStateError,
)
from src.medical.care_episode.referral.models import (
    ReferralEvent,
    ReferralOperationalEvent,
    ReferralRecord,
    ReferralState,
)
from src.medical.care_episode.referral.policy import CareEpisodeReferralPolicy
from src.medical.care_episode.referral.preview import build_scoped_preview
from src.medical.care_episode.referral.repository import CareEpisodeReferralRepository
from src.medical.follow_up.errors import (
    IdempotencyConflictError as FollowUpIdempotencyConflictError,
    InvalidActionError,
    StaleRevisionError,
    UnauthorizedRecipientError,
)
from src.medical.follow_up.models import ImpactKind
from src.medical.follow_up.service import FollowUpInboxService, get_follow_up_inbox_service
from src.medical.follow_up_export.errors import FollowUpExportError
from src.medical.follow_up_export.service import FollowUpSummaryExportService, get_follow_up_summary_export_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal, principal_from_mapping


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _digest_payload(payload: Dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


class CareEpisodeReferralService:
    def __init__(
        self,
        *,
        repository: CareEpisodeReferralRepository,
        follow_up: FollowUpInboxService,
        export: FollowUpSummaryExportService,
        policy: Optional[CareEpisodeReferralPolicy] = None,
    ) -> None:
        self._repo = repository
        self._follow_up = follow_up
        self._export = export
        self._policy = policy or CareEpisodeReferralPolicy.load()

    @property
    def policy(self) -> CareEpisodeReferralPolicy:
        return self._policy

    def _scope(self) -> Any:
        return self._policy.fixture_scope

    def _assert_patient_scope(self, principal: MedxWorkflowPrincipal, patient_id: str) -> None:
        if patient_id != self._scope().patient_id:
            raise ReferralScopeError("patient outside referral fixture scope")
        if not principal.allows_patient(patient_id):
            raise ReferralScopeError("principal lacks patient grant")

    def _idempotent(
        self,
        *,
        actor_id: str,
        referral_id: str,
        command_key: str,
        payload: Dict[str, Any],
        handler,
    ) -> Dict[str, Any]:
        scope = f"{actor_id}:referral:{referral_id}:{command_key}"
        digest = _digest_payload(payload)
        status, cached = self._repo.idempotency_check(scope, digest)
        if status == "conflict":
            raise ReferralIdempotencyConflictError(f"command_key {command_key} reused with different payload")
        if status == "replay" and cached is not None:
            return cached
        result = handler()
        self._repo.idempotency_store(scope, digest, result)
        return result

    def _accountable_from_obligation(self, obligation: Dict[str, Any]) -> tuple[str, str]:
        owner = str(obligation["accountable_owner_id"])
        team = self._policy.team_for_actor(owner)
        return team, owner

    def _append_event(
        self,
        record: ReferralRecord,
        *,
        event_type: ReferralOperationalEvent,
        actor_id: str,
        detail: Optional[Dict[str, Any]] = None,
    ) -> ReferralEvent:
        event = ReferralEvent(
            event_id=self._repo.new_event_id(),
            referral_id=record.referral_id,
            event_type=event_type,
            actor_id=actor_id,
            occurred_at=_utc_now(),
            accountable_team_id=record.accountable_team_id,
            accountable_owner_id=record.accountable_owner_id,
            evidence_summary_digest=record.evidence_summary_digest,
            detail=detail or {},
        )
        self._repo.append_event(event)
        return event

    def _save(self, record: ReferralRecord) -> ReferralRecord:
        record.updated_at = _utc_now()
        self._repo.save_referral(record)
        return record

    def _load(self, referral_id: str) -> ReferralRecord:
        try:
            return self._repo.get_referral(referral_id)
        except KeyError as exc:
            raise ReferralNotFoundError(str(exc)) from exc

    def _sync_accountable(self, record: ReferralRecord) -> ReferralRecord:
        ob = self._follow_up.get_obligation(record.obligation_id)
        team, owner = self._accountable_from_obligation(ob)
        record.accountable_team_id = team
        record.accountable_owner_id = owner
        record.linked_impact_ids = list(ob.get("linked_impact_ids") or [])
        return record

    def prepare_referral(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        obligation_id: str,
        case_id: str,
        case_checkpoint_id: str,
        command_key: str,
    ) -> Dict[str, Any]:
        scope = self._scope()
        self._policy.assert_fixture_actor(principal.actor_id, role="sending")
        if case_id != scope.case_id:
            raise ReferralScopeError("case_id outside fixture scope")

        def _handler() -> Dict[str, Any]:
            obligation = self._follow_up.get_obligation(obligation_id)
            self._assert_patient_scope(principal, str(obligation["patient_id"]))
            if str(obligation["accountable_owner_id"]) != scope.sending_owner_id:
                raise ReferralScopeError("obligation owner must be sending team for referral handoff")

            xfer = self._follow_up.propose_transfer(
                obligation_id=obligation_id,
                actor_id=scope.sending_owner_id,
                proposed_owner_id=scope.receiving_owner_id,
                expected_revision=int(obligation["revision"]),
                command_key=f"referral-xfer-{command_key}",
            )
            created = self._export.create_draft(
                principal,
                case_id=case_id,
                obligation_id=obligation_id,
                destination_id=scope.destination_id,
                checkpoint_id=case_checkpoint_id,
            )
            draft = created["draft"]
            preview_digest = str(created["preview"].get("receiver_payload_digest") or "")
            referral_id = f"referral-{uuid4().hex[:12]}"
            team, owner = self._accountable_from_obligation(xfer)
            record = ReferralRecord(
                referral_id=referral_id,
                episode_id=scope.episode_id,
                tenant_id=principal.tenant_id,
                patient_id=scope.patient_id,
                obligation_id=obligation_id,
                finding_id=str(obligation.get("finding_id") or scope.finding_id),
                case_id=case_id,
                case_checkpoint_id=case_checkpoint_id,
                sending_team_id=scope.sending_team_actor,
                sending_owner_id=scope.sending_owner_id,
                receiving_team_id=scope.receiving_team_actor,
                receiving_owner_id=scope.receiving_owner_id,
                destination_id=scope.destination_id,
                state=ReferralState.PREPARED,
                revision=1,
                summary_stale=False,
                export_draft_id=str(draft["draft_id"]),
                export_draft_version=int(draft["draft_version"]),
                export_approval_id=None,
                delivery_id=None,
                delivery_acknowledged=False,
                evidence_summary_digest=preview_digest,
                accepted_handoff_digest=None,
                accountable_team_id=team,
                accountable_owner_id=owner,
                created_at=_utc_now(),
                updated_at=_utc_now(),
            )
            self._save(record)
            event = self._append_event(
                record,
                event_type=ReferralOperationalEvent.REFERRAL_PREPARED,
                actor_id=principal.actor_id,
                detail={
                    "export_draft_id": record.export_draft_id,
                    "proposed_recipient": scope.receiving_owner_id,
                    "obligation_revision": int(xfer["revision"]),
                },
            )
            return {
                "referral": record.to_dict(),
                "export": created,
                "operational_event": event.to_dict(),
                "obligation": xfer,
            }

        payload = {"action": "prepare", "obligation_id": obligation_id, "case_id": case_id}
        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def approve_referral(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        self._policy.assert_fixture_actor(principal.actor_id, role="sending")

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if record.summary_stale:
                raise ReferralStaleSummaryError("summary stale — refresh draft after source change")
            if record.state not in {ReferralState.PREPARED, ReferralState.APPROVED}:
                raise ReferralStateError(f"cannot approve from state {record.state.value}")

            approved = self._export.approve_draft(
                principal,
                draft_id=record.export_draft_id,
                draft_version=record.export_draft_version,
                destination_id=record.destination_id,
                case_checkpoint_id=record.case_checkpoint_id,
                case_id=record.case_id,
            )
            record.export_approval_id = str(approved["approval"]["approval_id"])
            record.state = ReferralState.APPROVED
            record.revision += 1
            record = self._sync_accountable(record)
            self._save(record)
            event = self._append_event(
                record,
                event_type=ReferralOperationalEvent.REFERRAL_APPROVED,
                actor_id=principal.actor_id,
                detail={"approval_id": record.export_approval_id},
            )
            return {"referral": record.to_dict(), "approval": approved, "operational_event": event.to_dict()}

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={"action": "approve", "expected_revision": expected_revision},
            handler=_handler,
        )

    def send_referral(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        client_request_id: str,
        command_key: str,
        defer_delivery_ack: bool = False,
    ) -> Dict[str, Any]:
        self._policy.assert_fixture_actor(principal.actor_id, role="sending")

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if record.summary_stale:
                raise ReferralStaleSummaryError("summary stale — clinician review required before delivery")
            if record.state != ReferralState.APPROVED:
                raise ReferralStateError("referral must be approved before send")
            if not record.export_approval_id:
                raise ReferralStateError("missing export approval binding")

            sent = self._export.send_approved_summary(
                principal,
                draft_id=record.export_draft_id,
                draft_version=record.export_draft_version,
                approval_id=record.export_approval_id,
                client_request_id=client_request_id,
            )
            delivery = sent["delivery"]
            record.delivery_id = str(delivery["delivery_id"])
            if delivery.get("transport_outcome") == "transport_accepted":
                record.state = ReferralState.PENDING_RECEIVING_ACCEPTANCE
            else:
                record.state = ReferralState.APPROVED
            record.revision += 1
            team_before = record.accountable_team_id
            record = self._sync_accountable(record)
            self._save(record)

            events: List[Dict[str, Any]] = []
            if not defer_delivery_ack and delivery.get("transport_outcome") == "transport_accepted":
                record.delivery_acknowledged = True
                events.append(
                    self._append_event(
                        record,
                        event_type=ReferralOperationalEvent.DELIVERY_ACKNOWLEDGED,
                        actor_id=principal.actor_id,
                        detail={
                            "delivery_id": record.delivery_id,
                            "transport_outcome": delivery.get("transport_outcome"),
                            "accountability_note": "transport ack does not transfer responsibility",
                        },
                    ).to_dict()
                )
                self._save(record)

            return {
                "referral": record.to_dict(),
                "delivery": delivery,
                "idempotent_replay": sent.get("idempotent_replay", False),
                "operational_events": events,
                "accountable_team_unchanged": record.accountable_team_id == team_before,
            }

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={
                "action": "send",
                "expected_revision": expected_revision,
                "client_request_id": client_request_id,
                "defer_delivery_ack": defer_delivery_ack,
            },
            handler=_handler,
        )

    def acknowledge_delivery(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        """Record transport acknowledgment (may arrive after receiving acceptance)."""

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if not record.delivery_id:
                raise ReferralStateError("no delivery to acknowledge")
            if record.delivery_acknowledged:
                return {
                    "referral": record.to_dict(),
                    "idempotent_replay": True,
                    "operational_event": None,
                }
            record.delivery_acknowledged = True
            record.revision += 1
            team_before = record.accountable_team_id
            record = self._sync_accountable(record)
            event = self._append_event(
                record,
                event_type=ReferralOperationalEvent.DELIVERY_ACKNOWLEDGED,
                actor_id=principal.actor_id,
                detail={
                    "delivery_id": record.delivery_id,
                    "out_of_order_safe": True,
                    "accountable_team_after_ack": record.accountable_team_id,
                },
            )
            self._save(record)
            return {
                "referral": record.to_dict(),
                "operational_event": event.to_dict(),
                "accountable_team_unchanged": record.accountable_team_id == team_before,
                "idempotent_replay": False,
            }

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={"action": "delivery_ack", "expected_revision": expected_revision},
            handler=_handler,
        )

    def accept_referral(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        expected_obligation_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        self._policy.assert_fixture_actor(principal.actor_id, role="receiving")
        scope = self._scope()
        if principal.actor_id != scope.receiving_owner_id:
            raise ReferralScopeError("only authorized receiving owner may accept referral")

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if record.state in {ReferralState.DECLINED, ReferralState.WITHDRAWN, ReferralState.CLOSED}:
                raise ReferralStateError(f"terminal state {record.state.value}")
            if record.state == ReferralState.ACCEPTED:
                return {"referral": record.to_dict(), "idempotent_replay": True}

            try:
                accepted_ob = self._follow_up.accept_transfer(
                    obligation_id=record.obligation_id,
                    actor_id=scope.receiving_owner_id,
                    role="clinician",
                    expected_revision=expected_obligation_revision,
                    command_key=f"referral-accept-{command_key}",
                )
            except (StaleRevisionError, UnauthorizedRecipientError, InvalidActionError) as exc:
                raise ReferralConcurrentDecisionError(str(exc)) from exc
            except FollowUpIdempotencyConflictError as exc:
                raise ReferralIdempotencyConflictError(str(exc)) from exc

            record.state = ReferralState.ACCEPTED
            record.revision += 1
            record.accepted_handoff_digest = record.evidence_summary_digest
            record = self._sync_accountable(record)
            event = self._append_event(
                record,
                event_type=ReferralOperationalEvent.RECEIVING_TEAM_ACCEPTED,
                actor_id=principal.actor_id,
                detail={
                    "obligation_revision": int(accepted_ob["revision"]),
                    "prior_digest": record.evidence_summary_digest,
                },
            )
            self._save(record)
            return {
                "referral": record.to_dict(),
                "obligation": accepted_ob,
                "operational_event": event.to_dict(),
                "idempotent_replay": False,
            }

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={
                "action": "accept",
                "expected_revision": expected_revision,
                "expected_obligation_revision": expected_obligation_revision,
            },
            handler=_handler,
        )

    def decline_referral(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        expected_obligation_revision: int,
        reason: str,
        command_key: str,
    ) -> Dict[str, Any]:
        self._policy.assert_fixture_actor(principal.actor_id, role="receiving")

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if record.state in {ReferralState.ACCEPTED, ReferralState.DECLINED, ReferralState.CLOSED}:
                raise ReferralStateError(f"cannot decline from {record.state.value}")

            canceled = self._follow_up.cancel_transfer(
                obligation_id=record.obligation_id,
                actor_id=principal.actor_id,
                expected_revision=expected_obligation_revision,
                command_key=f"referral-decline-{command_key}",
            )
            record.state = ReferralState.DECLINED
            record.revision += 1
            record = self._sync_accountable(record)
            event = self._append_event(
                record,
                event_type=ReferralOperationalEvent.DECLINED,
                actor_id=principal.actor_id,
                detail={"reason": reason, "obligation_revision": int(canceled["revision"])},
            )
            self._save(record)
            return {"referral": record.to_dict(), "obligation": canceled, "operational_event": event.to_dict()}

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={"action": "decline", "expected_revision": expected_revision, "reason": reason},
            handler=_handler,
        )

    def request_information(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        purpose: str,
        command_key: str,
    ) -> Dict[str, Any]:
        self._policy.assert_fixture_actor(principal.actor_id, role="receiving")

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            record.revision += 1
            event = self._append_event(
                record,
                event_type=ReferralOperationalEvent.INFORMATION_REQUESTED,
                actor_id=principal.actor_id,
                detail={"purpose": purpose},
            )
            self._save(record)
            return {"referral": record.to_dict(), "operational_event": event.to_dict()}

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={"action": "info_request", "purpose": purpose},
            handler=_handler,
        )

    def withdraw_referral(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        expected_obligation_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        self._policy.assert_fixture_actor(principal.actor_id, role="sending")

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if record.state in {ReferralState.ACCEPTED, ReferralState.CLOSED}:
                raise ReferralStateError("cannot withdraw accepted referral")
            canceled = self._follow_up.cancel_transfer(
                obligation_id=record.obligation_id,
                actor_id=principal.actor_id,
                expected_revision=expected_obligation_revision,
                command_key=f"referral-withdraw-{command_key}",
            )
            record.state = ReferralState.WITHDRAWN
            record.revision += 1
            record = self._sync_accountable(record)
            self._save(record)
            return {"referral": record.to_dict(), "obligation": canceled}

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={"action": "withdraw", "expected_revision": expected_revision},
            handler=_handler,
        )

    def mark_summary_stale_after_source_change(
        self,
        *,
        referral_id: str,
        impact_id: str,
        finding_revision: int,
        summary: str,
        new_conclusion: str,
    ) -> Dict[str, Any]:
        """Called when radiology source report changes after referral preparation."""
        record = self._load(referral_id)
        from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter

        router = FollowUpWorkflowRouter(self._follow_up)
        router.dispatch(
            {
                "action": "record_impact",
                "impact_id": impact_id,
                "finding_id": record.finding_id,
                "patient_id": record.patient_id,
                "kind": ImpactKind.FINDING_CONCLUSION_AMENDED.value,
                "finding_revision": finding_revision,
                "summary": summary,
                "new_conclusion": new_conclusion,
            }
        )
        record = self._sync_accountable(record)
        stale_delivery = record.state in {
            ReferralState.PREPARED,
            ReferralState.APPROVED,
            ReferralState.DELIVERY_PENDING,
            ReferralState.PENDING_RECEIVING_ACCEPTANCE,
        }
        if stale_delivery:
            record.summary_stale = True
        record.revision += 1
        self._save(record)
        return {
            "referral": record.to_dict(),
            "stale": stale_delivery,
            "requires_review_before_delivery": stale_delivery,
            "change_brief_impact_id": impact_id,
        }

    def refresh_summary_after_review(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        self._policy.assert_fixture_actor(principal.actor_id, role="sending")

        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if not record.summary_stale:
                return {"referral": record.to_dict(), "refreshed": False}
            created = self._export.create_draft(
                principal,
                case_id=record.case_id,
                obligation_id=record.obligation_id,
                destination_id=record.destination_id,
                checkpoint_id=record.case_checkpoint_id,
                refresh_draft_id=record.export_draft_id,
            )
            draft = created["draft"]
            record.export_draft_id = str(draft["draft_id"])
            record.export_draft_version = int(draft["draft_version"])
            record.export_approval_id = None
            record.evidence_summary_digest = str(created["preview"].get("receiver_payload_digest") or "")
            record.summary_stale = False
            record.state = ReferralState.PREPARED
            record.revision += 1
            self._save(record)
            return {"referral": record.to_dict(), "refreshed": True, "export": created}

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={"action": "refresh_summary", "expected_revision": expected_revision},
            handler=_handler,
        )

    def change_brief_view_after_acceptance(self, principal: MedxWorkflowPrincipal, *, referral_id: str) -> Dict[str, Any]:
        record = self._load(referral_id)
        self._assert_patient_scope(principal, record.patient_id)
        ob = self._follow_up.get_obligation(record.obligation_id)
        impacts = []
        for impact_id in ob.get("linked_impact_ids") or []:
            impacts.append({"impact_id": impact_id, "exposure": "authorized_team"})
        return {
            "referral_id": referral_id,
            "accepted_handoff_digest": record.accepted_handoff_digest,
            "preserved_prior_handoff": True,
            "change_brief": {"linked_impacts": impacts, "finding_id": record.finding_id},
        }

    def preview(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        audience: str,
    ) -> Dict[str, Any]:
        record = self._load(referral_id)
        self._assert_patient_scope(principal, record.patient_id)
        export_preview = self._export.preview_for_clinician(
            principal,
            draft_id=record.export_draft_id,
            version=record.export_draft_version,
        )
        return build_scoped_preview(
            policy=self._policy,
            principal=principal,
            export_preview=export_preview,
            audience=audience,
        )

    def close_referral(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        referral_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        def _handler() -> Dict[str, Any]:
            record = self._load(referral_id)
            if record.revision != expected_revision:
                raise ReferralConcurrentDecisionError("referral revision mismatch")
            if record.state != ReferralState.ACCEPTED:
                raise ReferralStateError("referral must be accepted before close")
            record.state = ReferralState.CLOSED
            record.revision += 1
            event = self._append_event(
                record,
                event_type=ReferralOperationalEvent.CLOSED,
                actor_id=principal.actor_id,
                detail={},
            )
            self._save(record)
            return {"referral": record.to_dict(), "operational_event": event.to_dict()}

        return self._idempotent(
            actor_id=principal.actor_id,
            referral_id=referral_id,
            command_key=command_key,
            payload={"action": "close", "expected_revision": expected_revision},
            handler=_handler,
        )

    def checkpoint_timeline(self, referral_id: str) -> Dict[str, Any]:
        record = self._load(referral_id)
        events = self._repo.list_events(referral_id)
        timeline = [
            {
                "event_type": e.event_type.value,
                "accountable_team_id": e.accountable_team_id,
                "accountable_owner_id": e.accountable_owner_id,
                "evidence_summary_digest": e.evidence_summary_digest,
                "occurred_at": e.occurred_at,
            }
            for e in events
        ]
        return {
            "referral": record.to_dict(),
            "timeline": timeline,
            "current_accountable_team_id": record.accountable_team_id,
            "current_accountable_owner_id": record.accountable_owner_id,
        }


def _referral_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_CARE_EPISODE_REFERRAL_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/medx_care_episode_referral.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


@lru_cache(maxsize=1)
def get_care_episode_referral_service() -> CareEpisodeReferralService:
    return CareEpisodeReferralService(
        repository=CareEpisodeReferralRepository(db_path=_referral_db_path()),
        follow_up=get_follow_up_inbox_service(),
        export=get_follow_up_summary_export_service(),
    )


def clear_care_episode_referral_cache() -> None:
    get_care_episode_referral_service.cache_clear()  # type: ignore[attr-defined]


def principal_for_fixture(actor_id: str) -> MedxWorkflowPrincipal:
    policy = CareEpisodeReferralPolicy.load()
    scope = policy.fixture_scope
    if actor_id == scope.sending_owner_id or actor_id == scope.sending_team_actor:
        caps = ["medx:read", "medx:review", "medx:assignment"]
        sources = list(policy.sender_resolvable_namespaces) + ["*"]
        aid = scope.sending_owner_id
    elif actor_id == scope.receiving_owner_id or actor_id == scope.receiving_team_actor:
        caps = ["medx:read", "medx:review", "medx:assignment"]
        sources = list(policy.receiver_resolvable_namespaces)
        aid = scope.receiving_owner_id
    else:
        raise ReferralScopeError("unknown fixture actor")
    mapping = {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": caps,
        "patient_grants": [scope.patient_id],
        "source_grants": sources,
    }
    principal = principal_from_mapping(aid, mapping, auth_source="referral_fixture")
    if principal is None:
        raise ReferralScopeError("failed to build principal")
    return principal