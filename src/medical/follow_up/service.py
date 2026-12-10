"""Durable clinician follow-up obligations — state transitions with idempotent commands."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from src.medical.follow_up.authz import filter_obligations_for_viewer
from src.medical.follow_up.clock import Clock, SystemClock
from src.medical.follow_up.errors import (
    ClosureEvidenceError,
    IdempotencyConflictError,
    InvalidActionError,
    NotFoundError,
    StaleRevisionError,
    UnauthorizedRecipientError,
)
from src.medical.follow_up.models import (
    ClinicianObligation,
    ClosureEvidence,
    FindingRecord,
    FollowUpResult,
    ImpactKind,
    ImpactRecord,
    ObligationAction,
    ObligationStatus,
    ObligationTransition,
    PendingTransfer,
    ReopenKind,
)
from src.medical.follow_up.policy import FollowUpPolicy
from src.medical.follow_up.repository import FollowUpRepository
from src.medical.follow_up.synthetic_notifications import SyntheticNotificationBus


TransactionHook = Optional[Callable[[str, ClinicianObligation, ObligationTransition], None]]


class FollowUpInboxService:
    """Owns obligation lifecycle; writes transitions and state in one repository transaction."""

    def __init__(
        self,
        *,
        repository: FollowUpRepository,
        policy: FollowUpPolicy,
        clock: Optional[Clock] = None,
        notifications: Optional[SyntheticNotificationBus] = None,
        transaction_hook: TransactionHook = None,
    ) -> None:
        self._repo = repository
        self._policy = policy
        self._clock = clock or SystemClock()
        self._notifications = notifications or SyntheticNotificationBus()
        self._transaction_hook = transaction_hook

    @property
    def policy(self) -> FollowUpPolicy:
        return self._policy

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    def _idempotency_scope(self, actor_id: str, resource_id: str, command_key: str) -> str:
        return f"{actor_id}:obligation:{resource_id}:{command_key}"

    def _run_idempotent(
        self,
        *,
        actor_id: str,
        obligation_id: str,
        command_key: str,
        payload: Dict[str, Any],
        handler: Callable[[], Dict[str, Any]],
    ) -> Dict[str, Any]:
        scope = self._idempotency_scope(actor_id, obligation_id, command_key)
        status, cached = self._repo.check_idempotency(scope, payload)
        if status == "conflict":
            raise IdempotencyConflictError(f"command_key {command_key} reused with different payload")
        if status == "replay" and cached is not None:
            return cached
        result = handler()
        self._repo.store_idempotency(scope, payload, result)
        return result

    def _assert_revision(self, obligation: ClinicianObligation, expected_revision: Optional[int]) -> None:
        if expected_revision is None:
            return
        if obligation.revision != expected_revision:
            raise StaleRevisionError(
                f"expected revision {expected_revision}, current {obligation.revision}"
            )

    def _commit_change(
        self,
        obligation: ClinicianObligation,
        transition: ObligationTransition,
        *,
        phase: str,
    ) -> ClinicianObligation:
        obligation.updated_at = self._now_iso()
        if self._transaction_hook:
            self._transaction_hook(phase, obligation, transition)
        self._repo.atomic_obligation_update(obligation, transition)
        return obligation

    def seed_finding(self, finding: FindingRecord) -> FindingRecord:
        self._repo.save_finding(finding)
        return finding

    def ensure_obligation(
        self,
        *,
        finding_id: str,
        owner_id: str,
        why_open: Optional[str] = None,
        site_id: Optional[str] = None,
    ) -> ClinicianObligation:
        finding = self._repo.get_finding(finding_id)
        if finding is None:
            raise NotFoundError(f"finding not found: {finding_id}")
        existing = self._repo.get_obligation_by_logical_key(
            finding.patient_id, finding.finding_id, self._policy.policy_id
        )
        if existing:
            return existing
        now = self._now_iso()
        due = self._clock.now() + timedelta(hours=self._policy.default_due_hours)
        release_ref: Optional[str] = None
        resolved_site = site_id
        if resolved_site:
            try:
                from src.medical.site_policy.capabilities import SitePolicyCapability
                from src.medical.site_policy.service import get_site_policy_release_service

                binding = get_site_policy_release_service().resolver.capability_binding(
                    resolved_site, SitePolicyCapability.ACCESS_LIFECYCLE
                )
                if binding:
                    release_ref = str(binding.get("release_reference_id") or "")
            except Exception:
                release_ref = None
        obligation = ClinicianObligation(
            obligation_id=str(uuid4()),
            patient_id=finding.patient_id,
            finding_id=finding.finding_id,
            policy_id=self._policy.policy_id,
            policy_version=self._policy.policy_version,
            site_id=resolved_site,
            site_policy_release_ref=release_ref,
            accountable_owner_id=owner_id,
            status=ObligationStatus.OPEN,
            revision=1,
            due_at=due.isoformat(),
            why_open=why_open or f"Follow up on {finding.finding_type}: {finding.conclusion}",
            created_at=now,
            updated_at=now,
        )
        transition = ObligationTransition(
            transition_id=str(uuid4()),
            obligation_id=obligation.obligation_id,
            action=ObligationAction.OPENED,
            actor_id="system",
            occurred_at=now,
            from_revision=0,
            to_revision=1,
            detail={"created": True},
        )
        self._commit_change(obligation, transition, phase="after_state")
        self._notifications.publish(owner_id, "obligation_created", {"obligation_id": obligation.obligation_id})
        return obligation

    def _obligation_view(self, obligation: ClinicianObligation) -> Dict[str, Any]:
        data = obligation.to_dict()
        data["closure_requirements"]["eligible_result_kinds"] = list(self._policy.eligible_result_kinds)
        data["is_overdue"] = self._is_overdue(obligation)
        data["history"] = [t.to_dict() for t in self._repo.list_transitions(obligation.obligation_id)]
        if obligation.status != ObligationStatus.CLOSED:
            data["evidence_required_to_close"] = {
                "same_patient_result": True,
                "review_of_exact_result_version": True,
                "eligible_result_kinds": list(self._policy.eligible_result_kinds),
            }
        else:
            data["evidence_required_to_close"] = None
        return data

    def _is_overdue(self, obligation: ClinicianObligation) -> bool:
        if obligation.status == ObligationStatus.CLOSED:
            return False
        due = datetime.fromisoformat(obligation.due_at)
        return self._clock.now() > due

    def get_obligation(self, obligation_id: str) -> Dict[str, Any]:
        obligation = self._repo.get_obligation(obligation_id)
        if obligation is None:
            raise NotFoundError(f"obligation not found: {obligation_id}")
        return self._obligation_view(obligation)

    def list_inbox(
        self,
        *,
        viewer_id: str,
        role: str,
        status: Optional[str] = None,
        patient_id: Optional[str] = None,
        overdue_only: bool = False,
    ) -> Dict[str, Any]:
        parsed_status = ObligationStatus(status) if status else None
        all_rows = self._repo.list_obligations(status=parsed_status, patient_id=patient_id)
        visible = filter_obligations_for_viewer(all_rows, viewer_id=viewer_id, role=role)
        items = [self._obligation_view(o) for o in visible]
        if overdue_only:
            items = [i for i in items if i.get("is_overdue")]
        totals = {
            "count": len(items),
            "open": sum(1 for i in items if i["status"] == ObligationStatus.OPEN.value),
            "pending_transfer": sum(1 for i in items if i["status"] == ObligationStatus.PENDING_TRANSFER.value),
            "closed": sum(1 for i in items if i["status"] == ObligationStatus.CLOSED.value),
            "overdue": sum(1 for i in items if i.get("is_overdue")),
        }
        return {"items": items, "totals": totals, "viewer_id": viewer_id, "role": role}

    def register_result(self, result: FollowUpResult) -> Dict[str, Any]:
        if result.kind not in self._policy.eligible_result_kinds:
            raise InvalidActionError(f"result kind {result.kind} not eligible per policy")
        self._repo.save_result(result)
        return result.to_dict()

    def record_impact(self, impact: ImpactRecord) -> Dict[str, Any]:
        self._repo.save_impact(impact)
        dedupe = f"impact:{impact.impact_id}"
        if not self._repo.enqueue_reconciliation(
            dedupe,
            {"impact_id": impact.impact_id, "finding_id": impact.finding_id},
        ):
            return {"impact": impact.to_dict(), "reconciled": False, "queued": False}
        self.reconcile_pending()
        return {"impact": impact.to_dict(), "reconciled": True, "queued": True}

    def reconcile_pending(self) -> int:
        processed = 0
        for job in self._repo.list_pending_reconciliation():
            impact = self._repo.get_impact(job["impact_id"])
            if impact is None:
                self._repo.mark_reconciliation_done(f"impact:{job['impact_id']}")
                continue
            self._apply_impact(impact)
            self._repo.mark_reconciliation_done(f"impact:{impact.impact_id}")
            processed += 1
        return processed

    def _apply_impact(self, impact: ImpactRecord) -> None:
        obligation = self._repo.get_obligation_by_logical_key(
            impact.patient_id, impact.finding_id, self._policy.policy_id
        )
        if obligation is None:
            return
        if impact.impact_id in obligation.linked_impact_ids:
            return
        finding = self._repo.get_finding(impact.finding_id)
        if finding and impact.kind == ImpactKind.FINDING_CONCLUSION_AMENDED:
            if impact.new_conclusion:
                finding = FindingRecord(
                    finding_id=finding.finding_id,
                    patient_id=finding.patient_id,
                    finding_type=finding.finding_type,
                    conclusion=impact.new_conclusion,
                    revision=impact.finding_revision,
                    recommendation=finding.recommendation,
                )
                self._repo.save_finding(finding)
        from_rev = obligation.revision
        obligation.revision += 1
        obligation.linked_impact_ids.append(impact.impact_id)
        obligation.why_open = impact.summary or obligation.why_open
        detail: Dict[str, Any] = {"impact_id": impact.impact_id, "impact_kind": impact.kind.value}
        if obligation.status == ObligationStatus.CLOSED:
            if impact.kind == ImpactKind.FINDING_CONCLUSION_AMENDED and self._policy.reopen_on_finding_amendment:
                obligation = self._reopen_locked(obligation, ReopenKind.RECOMMENDATION_CHANGED, impact, detail)
            elif impact.kind in (
                ImpactKind.CLOSURE_RESULT_CORRECTED,
                ImpactKind.CLOSURE_RESULT_WITHDRAWN,
            ) and (self._policy.reopen_on_result_correction or self._policy.reopen_on_result_withdrawal):
                obligation = self._reopen_locked(obligation, ReopenKind.CLOSURE_INVALIDATED, impact, detail)
        else:
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation.obligation_id,
                action=ObligationAction.IMPACT_RECORDED,
                actor_id="system",
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail=detail,
            )
            self._commit_change(obligation, transition, phase="after_state")

    def _reopen_locked(
        self,
        obligation: ClinicianObligation,
        reopen_kind: ReopenKind,
        impact: ImpactRecord,
        detail: Dict[str, Any],
    ) -> ClinicianObligation:
        from_rev = obligation.revision
        if self._policy.retain_prior_closure_evidence and obligation.closure_evidence:
            snap = {
                "closure_evidence": obligation.closure_evidence.to_dict(),
                "reopen_kind": reopen_kind.value,
                "impact_id": impact.impact_id,
            }
            obligation.prior_closure_snapshots.append(snap)
        obligation.status = ObligationStatus.OPEN
        obligation.closure_evidence = None
        obligation.reopen_kind = reopen_kind
        detail["reopen_kind"] = reopen_kind.value
        transition = ObligationTransition(
            transition_id=str(uuid4()),
            obligation_id=obligation.obligation_id,
            action=ObligationAction.REOPEN,
            actor_id="system",
            occurred_at=self._now_iso(),
            from_revision=from_rev,
            to_revision=obligation.revision,
            detail=detail,
        )
        self._notifications.publish(
            obligation.accountable_owner_id,
            "obligation_reopened",
            {"obligation_id": obligation.obligation_id, "reopen_kind": reopen_kind.value},
        )
        return self._commit_change(obligation, transition, phase="after_state")

    def acknowledge(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        payload = {"action": "acknowledge", "expected_revision": expected_revision}

        def _handler() -> Dict[str, Any]:
            obligation = self._repo.get_obligation(obligation_id)
            if obligation is None:
                raise NotFoundError(f"obligation not found: {obligation_id}")
            self._assert_revision(obligation, expected_revision)
            if obligation.status == ObligationStatus.CLOSED:
                raise InvalidActionError("cannot acknowledge closed obligation")
            from_rev = obligation.revision
            obligation.revision += 1
            obligation.acknowledged_at = self._now_iso()
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                action=ObligationAction.ACKNOWLEDGE,
                actor_id=actor_id,
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail={"status": obligation.status.value},
            )
            updated = self._commit_change(obligation, transition, phase="after_state")
            return self._obligation_view(updated)

        return self._run_idempotent(
            actor_id=actor_id,
            obligation_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def propose_transfer(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        proposed_owner_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        payload = {
            "action": "propose_transfer",
            "proposed_owner_id": proposed_owner_id,
            "expected_revision": expected_revision,
        }

        def _handler() -> Dict[str, Any]:
            obligation = self._repo.get_obligation(obligation_id)
            if obligation is None:
                raise NotFoundError(f"obligation not found: {obligation_id}")
            self._assert_revision(obligation, expected_revision)
            if obligation.status == ObligationStatus.CLOSED:
                raise InvalidActionError("cannot transfer closed obligation")
            from_rev = obligation.revision
            obligation.revision += 1
            obligation.status = ObligationStatus.PENDING_TRANSFER
            obligation.pending_transfer = PendingTransfer(
                proposed_owner_id=proposed_owner_id,
                proposed_by_id=actor_id,
                proposed_at=self._now_iso(),
            )
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                action=ObligationAction.PROPOSE_TRANSFER,
                actor_id=actor_id,
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail={"proposed_owner_id": proposed_owner_id},
            )
            updated = self._commit_change(obligation, transition, phase="after_state")
            self._notifications.publish(
                proposed_owner_id,
                "transfer_proposed",
                {"obligation_id": obligation_id, "from": actor_id},
            )
            return self._obligation_view(updated)

        return self._run_idempotent(
            actor_id=actor_id,
            obligation_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def accept_transfer(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        role: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        payload = {"action": "accept_transfer", "expected_revision": expected_revision}

        def _handler() -> Dict[str, Any]:
            obligation = self._repo.get_obligation(obligation_id)
            if obligation is None:
                raise NotFoundError(f"obligation not found: {obligation_id}")
            self._assert_revision(obligation, expected_revision)
            if obligation.status != ObligationStatus.PENDING_TRANSFER or obligation.pending_transfer is None:
                raise InvalidActionError("no pending transfer")
            pending = obligation.pending_transfer
            if actor_id != pending.proposed_owner_id:
                raise UnauthorizedRecipientError("only proposed recipient may accept transfer")
            if role not in self._policy.authorized_recipient_roles:
                raise UnauthorizedRecipientError("role not authorized to accept transfers")
            from_rev = obligation.revision
            obligation.revision += 1
            former = obligation.accountable_owner_id
            obligation.accountable_owner_id = pending.proposed_owner_id
            obligation.pending_transfer = None
            obligation.status = ObligationStatus.OPEN
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                action=ObligationAction.ACCEPT_TRANSFER,
                actor_id=actor_id,
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail={"former_owner_id": former},
            )
            updated = self._commit_change(obligation, transition, phase="after_state")
            return self._obligation_view(updated)

        return self._run_idempotent(
            actor_id=actor_id,
            obligation_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def cancel_transfer(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        payload = {"action": "cancel_transfer", "expected_revision": expected_revision}

        def _handler() -> Dict[str, Any]:
            obligation = self._repo.get_obligation(obligation_id)
            if obligation is None:
                raise NotFoundError(f"obligation not found: {obligation_id}")
            self._assert_revision(obligation, expected_revision)
            if obligation.status != ObligationStatus.PENDING_TRANSFER:
                raise InvalidActionError("no pending transfer to cancel")
            from_rev = obligation.revision
            obligation.revision += 1
            obligation.pending_transfer = None
            obligation.status = ObligationStatus.OPEN
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                action=ObligationAction.CANCEL_TRANSFER,
                actor_id=actor_id,
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail={},
            )
            updated = self._commit_change(obligation, transition, phase="after_state")
            return self._obligation_view(updated)

        return self._run_idempotent(
            actor_id=actor_id,
            obligation_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def record_result_arrival(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        result_id: str,
        result_version: int,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        payload = {
            "action": "result_arrival",
            "result_id": result_id,
            "result_version": result_version,
            "expected_revision": expected_revision,
        }

        def _handler() -> Dict[str, Any]:
            obligation = self._repo.get_obligation(obligation_id)
            if obligation is None:
                raise NotFoundError(f"obligation not found: {obligation_id}")
            self._assert_revision(obligation, expected_revision)
            result = self._repo.get_result(result_id, result_version)
            if result is None:
                raise NotFoundError("result not found")
            if result.patient_id != obligation.patient_id:
                raise ClosureEvidenceError("result belongs to different patient")
            from_rev = obligation.revision
            obligation.revision += 1
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                action=ObligationAction.RESULT_ARRIVAL,
                actor_id=actor_id,
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail={"result_id": result_id, "result_version": result_version},
            )
            updated = self._commit_change(obligation, transition, phase="after_state")
            return self._obligation_view(updated)

        return self._run_idempotent(
            actor_id=actor_id,
            obligation_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def record_result_review(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        result_id: str,
        result_version: int,
        review_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        payload = {
            "action": "result_review",
            "result_id": result_id,
            "result_version": result_version,
            "review_id": review_id,
            "expected_revision": expected_revision,
        }

        def _handler() -> Dict[str, Any]:
            obligation = self._repo.get_obligation(obligation_id)
            if obligation is None:
                raise NotFoundError(f"obligation not found: {obligation_id}")
            self._assert_revision(obligation, expected_revision)
            result = self._repo.get_result(result_id, result_version)
            if result is None:
                raise NotFoundError("result not found")
            if result.patient_id != obligation.patient_id:
                raise ClosureEvidenceError("result belongs to different patient")
            self._repo.save_review(review_id, result_id, result_version, actor_id, self._now_iso())
            from_rev = obligation.revision
            obligation.revision += 1
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                action=ObligationAction.RESULT_REVIEW,
                actor_id=actor_id,
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail={"result_id": result_id, "result_version": result_version, "review_id": review_id},
            )
            updated = self._commit_change(obligation, transition, phase="after_state")
            return self._obligation_view(updated)

        return self._run_idempotent(
            actor_id=actor_id,
            obligation_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def close_obligation(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        result_id: str,
        result_version: int,
        review_id: str,
        expected_revision: int,
        command_key: str,
    ) -> Dict[str, Any]:
        payload = {
            "action": "close",
            "result_id": result_id,
            "result_version": result_version,
            "review_id": review_id,
            "expected_revision": expected_revision,
        }

        def _handler() -> Dict[str, Any]:
            obligation = self._repo.get_obligation(obligation_id)
            if obligation is None:
                raise NotFoundError(f"obligation not found: {obligation_id}")
            self._assert_revision(obligation, expected_revision)
            if obligation.status == ObligationStatus.CLOSED:
                raise InvalidActionError("already closed")
            result = self._repo.get_result(result_id, result_version)
            if result is None:
                raise ClosureEvidenceError("eligible result missing")
            if result.patient_id != obligation.patient_id:
                raise ClosureEvidenceError("result patient mismatch")
            if result.finding_id != obligation.finding_id:
                raise ClosureEvidenceError("result finding mismatch")
            if result.withdrawn:
                raise ClosureEvidenceError("cannot close on withdrawn result")
            if result.kind not in self._policy.eligible_result_kinds:
                raise ClosureEvidenceError("result kind not eligible")
            if not self._repo.has_review(result_id, result_version, review_id):
                raise ClosureEvidenceError("review of exact result version required")
            from_rev = obligation.revision
            obligation.revision += 1
            obligation.status = ObligationStatus.CLOSED
            obligation.closure_evidence = ClosureEvidence(
                result_id=result_id,
                result_version=result_version,
                review_id=review_id,
                reviewer_id=actor_id,
                reviewed_at=self._now_iso(),
            )
            obligation.pending_transfer = None
            transition = ObligationTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                action=ObligationAction.CLOSE,
                actor_id=actor_id,
                occurred_at=self._now_iso(),
                from_revision=from_rev,
                to_revision=obligation.revision,
                detail={"closure_evidence": obligation.closure_evidence.to_dict()},
            )
            updated = self._commit_change(obligation, transition, phase="after_state")
            return self._obligation_view(updated)

        return self._run_idempotent(
            actor_id=actor_id,
            obligation_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def set_transaction_hook(self, hook: TransactionHook) -> None:
        self._transaction_hook = hook

    def list_notifications(self, recipient_id: str) -> List[Dict[str, Any]]:
        return self._notifications.list_for(recipient_id)

    def record_companion_event(
        self,
        *,
        obligation_id: str,
        actor_id: str,
        action: ObligationAction,
        detail: Dict[str, Any],
        expected_revision: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Append obligation history for patient-companion actions without closing the obligation."""
        obligation = self._repo.get_obligation(obligation_id)
        if obligation is None:
            raise NotFoundError(f"obligation not found: {obligation_id}")
        self._assert_revision(obligation, expected_revision)
        from_rev = obligation.revision
        obligation.revision += 1
        transition = ObligationTransition(
            transition_id=str(uuid4()),
            obligation_id=obligation_id,
            action=action,
            actor_id=actor_id,
            occurred_at=self._now_iso(),
            from_revision=from_rev,
            to_revision=obligation.revision,
            detail=dict(detail),
        )
        updated = self._commit_change(obligation, transition, phase="after_state")
        return self._obligation_view(updated)


def build_follow_up_service(
    *,
    db_path: str = ":memory:",
    policy: Optional[FollowUpPolicy] = None,
    clock: Optional[Clock] = None,
) -> FollowUpInboxService:
    return FollowUpInboxService(
        repository=FollowUpRepository(db_path=db_path),
        policy=policy or FollowUpPolicy.load(),
        clock=clock,
    )


def _follow_up_db_path() -> str:
    import os
    from pathlib import Path

    override = (os.environ.get("S3M_MEDX_FOLLOW_UP_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/follow_up_inbox.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


@lru_cache(maxsize=1)
def get_follow_up_inbox_service() -> FollowUpInboxService:
    return build_follow_up_service(db_path=_follow_up_db_path())