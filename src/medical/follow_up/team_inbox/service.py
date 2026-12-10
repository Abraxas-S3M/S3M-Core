"""Department team inbox — coverage-aware queue, referrals, durable escalation worker."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from src.medical.follow_up.clock import Clock, SystemClock
from src.medical.follow_up.errors import IdempotencyConflictError, NotFoundError
from src.medical.follow_up.models import ObligationStatus
from src.medical.follow_up.policy import FollowUpPolicy
from src.medical.follow_up.repository import FollowUpRepository
from src.medical.follow_up.service import FollowUpInboxService
from src.medical.follow_up.team_inbox.access import (
    filter_work_item_for_principal,
    team_grant_active,
    workload_counts,
)
from src.medical.follow_up.team_inbox.coverage import resolve_covering_actor
from src.medical.follow_up.team_inbox.errors import (
    ReferralError,
    TeamGrantError,
    UnauthorizedUrgencySourceError,
)
from src.medical.follow_up.team_inbox.models import (
    EscalationMilestone,
    PendingReason,
    ReferralStatus,
    TeamInboxTransition,
    TeamInboxTransitionKind,
    TeamReferral,
    TeamWorkItem,
)
from src.medical.follow_up.team_inbox.policy import DepartmentInboxPolicy
from src.medical.follow_up.team_inbox.queue import build_priority_explanation, sort_work_items
from src.medical.follow_up.team_inbox.repository import TeamInboxRepository

CompanionPendingFn = Optional[Callable[[str], Optional[str]]]


class FollowUpTeamInboxService:
    def __init__(
        self,
        *,
        follow_up: FollowUpInboxService,
        team_repo: TeamInboxRepository,
        department_policy: DepartmentInboxPolicy,
        follow_up_policy: Optional[FollowUpPolicy] = None,
        clock: Optional[Clock] = None,
        companion_pending_for_obligation: CompanionPendingFn = None,
    ) -> None:
        self._follow_up = follow_up
        self._team_repo = team_repo
        self._dept = department_policy
        self._policy = follow_up_policy or follow_up.policy
        self._clock = clock or SystemClock()
        self._companion_pending = companion_pending_for_obligation

    @property
    def department_policy(self) -> DepartmentInboxPolicy:
        return self._dept

    def _now(self) -> datetime:
        now = self._clock.now()
        if now.tzinfo is None:
            return now.replace(tzinfo=timezone.utc)
        return now

    def _now_iso(self) -> str:
        return self._now().isoformat()

    def _require_team_grant(self, actor_id: str) -> str:
        grant = team_grant_active(self._dept, actor_id=actor_id, at=self._now())
        if grant is None:
            raise TeamGrantError(f"no active team grant for actor {actor_id}")
        return grant

    def enroll_obligation(
        self,
        *,
        obligation_id: str,
        source_id: str,
        recorded_urgency: Optional[str] = None,
    ) -> Dict[str, Any]:
        obligation = self._follow_up._repo.get_obligation(obligation_id)  # noqa: SLF001 — synthetic demo coupling
        if obligation is None:
            raise NotFoundError(f"obligation not found: {obligation_id}")
        if obligation.policy_id != self._dept.follow_up_policy_id:
            raise ReferralError("obligation policy does not match department follow-up policy")
        meta = {
            "department_id": self._dept.department_id,
            "source_id": source_id,
            "recorded_urgency": recorded_urgency,
            "escalation_milestone_ids": [],
        }
        self._team_repo.upsert_meta(obligation_id, meta)
        self._ensure_milestones(obligation_id, obligation.due_at)
        return {"obligation_id": obligation_id, "meta": meta}

    def _ensure_milestones(self, obligation_id: str, due_at: str) -> None:
        due = datetime.fromisoformat(due_at.replace("Z", "+00:00"))
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        for spec in self._dept.escalation_milestones:
            if spec.hours_before_due is not None:
                fire = due - timedelta(hours=spec.hours_before_due)
            elif spec.hours_after_due is not None:
                fire = due + timedelta(hours=spec.hours_after_due)
            else:
                continue
            self._team_repo.schedule_milestone(
                EscalationMilestone(
                    milestone_id=spec.milestone_id,
                    obligation_id=obligation_id,
                    fire_at=fire.isoformat(),
                    urgency_label=spec.urgency_label,
                )
            )

    def record_urgency(
        self,
        *,
        obligation_id: str,
        source_id: str,
        urgency_label: str,
        actor_id: str,
    ) -> Dict[str, Any]:
        if source_id not in self._dept.authorized_urgency_sources:
            raise UnauthorizedUrgencySourceError(f"source {source_id} not authorized for urgency recording")
        meta = self._team_repo.get_meta(obligation_id) or {}
        meta["recorded_urgency"] = urgency_label
        meta["urgency_source_id"] = source_id
        self._team_repo.upsert_meta(obligation_id, meta)
        transition = TeamInboxTransition(
            transition_id=str(uuid4()),
            obligation_id=obligation_id,
            kind=TeamInboxTransitionKind.URGENCY_RECORDED,
            actor_id=actor_id,
            occurred_at=self._now_iso(),
            detail={"source_id": source_id, "urgency_label": urgency_label},
        )
        self._team_repo.append_transition(transition)
        return {"obligation_id": obligation_id, "recorded_urgency": urgency_label, "source_id": source_id}

    def open_referral(
        self,
        *,
        obligation_id: str,
        target_team_id: str,
        opened_by_actor_id: str,
    ) -> Dict[str, Any]:
        self._require_team_grant(opened_by_actor_id)
        obligation = self._follow_up._repo.get_obligation(obligation_id)  # noqa: SLF001
        if obligation is None:
            raise NotFoundError(f"obligation not found: {obligation_id}")
        if target_team_id not in self._dept.referral_teams:
            raise ReferralError(f"unknown referral team {target_team_id}")
        referral = TeamReferral(
            referral_id=str(uuid4()),
            obligation_id=obligation_id,
            patient_id=obligation.patient_id,
            department_id=self._dept.department_id,
            origin_team_id=self._dept.responsible_team_id,
            origin_accountable_owner_id=obligation.accountable_owner_id,
            target_team_id=target_team_id,
            status=ReferralStatus.OPEN,
            opened_at=self._now_iso(),
            opened_by_actor_id=opened_by_actor_id,
            history=[
                {
                    "event": "opened",
                    "at": self._now_iso(),
                    "by": opened_by_actor_id,
                    "origin_owner": obligation.accountable_owner_id,
                }
            ],
        )
        self._team_repo.save_referral(referral)
        self._team_repo.append_transition(
            TeamInboxTransition(
                transition_id=str(uuid4()),
                obligation_id=obligation_id,
                kind=TeamInboxTransitionKind.REFERRAL_OPENED,
                actor_id=opened_by_actor_id,
                occurred_at=self._now_iso(),
                detail={"referral_id": referral.referral_id, "target_team_id": target_team_id},
            )
        )
        return referral.to_dict()

    def cover_referral(
        self,
        *,
        referral_id: str,
        covering_actor_id: str,
    ) -> Dict[str, Any]:
        self._require_team_grant(covering_actor_id)
        referral = self._team_repo.get_referral(referral_id)
        if referral is None:
            raise NotFoundError(f"referral not found: {referral_id}")
        members = self._dept.referral_teams.get(referral.target_team_id, ())
        if covering_actor_id not in members:
            raise ReferralError("covering actor is not a member of target referral team")
        if referral.status != ReferralStatus.OPEN:
            raise ReferralError("referral is not open")
        obligation = self._follow_up._repo.get_obligation(referral.obligation_id)  # noqa: SLF001
        accountable = obligation.accountable_owner_id if obligation else referral.origin_accountable_owner_id
        referral.status = ReferralStatus.COVERED
        referral.covered_by_actor_id = covering_actor_id
        referral.covered_at = self._now_iso()
        referral.history.append(
            {
                "event": "covered",
                "at": referral.covered_at,
                "by": covering_actor_id,
                "origin_owner_preserved": accountable,
            }
        )
        self._team_repo.save_referral(referral)
        coverage = resolve_covering_actor(self._dept, at=self._now())
        self._team_repo.append_transition(
            TeamInboxTransition(
                transition_id=str(uuid4()),
                obligation_id=referral.obligation_id,
                kind=TeamInboxTransitionKind.REFERRAL_COVERED,
                actor_id=covering_actor_id,
                occurred_at=self._now_iso(),
                detail={
                    "referral_id": referral_id,
                    "origin_accountable_owner_id": accountable,
                    "department_covering_actor": coverage["covering_actor_id"],
                },
            )
        )
        return referral.to_dict()

    def _classify_obligation(self, obligation_view: Dict[str, Any], *, covering_actor_id: str) -> List[PendingReason]:
        reasons: List[PendingReason] = []
        owner = str(obligation_view.get("accountable_owner_id") or "")
        if owner not in self._dept.team_members:
            reasons.append(PendingReason.UNASSIGNED)
        status = obligation_view.get("status")
        if status == ObligationStatus.PENDING_TRANSFER.value:
            reasons.append(PendingReason.PENDING_TRANSFER)
        if status in (ObligationStatus.OPEN.value, ObligationStatus.PENDING_TRANSFER.value):
            if not obligation_view.get("acknowledged_at"):
                reasons.append(PendingReason.NEEDS_ACKNOWLEDGMENT)
            reasons.append(PendingReason.DUE_FOLLOW_UP)
        meta = self._team_repo.get_meta(str(obligation_view["obligation_id"])) or {}
        if meta.get("last_escalation_milestone"):
            reasons.append(PendingReason.ESCALATED)
        for ref in self._team_repo.list_referrals_for_obligation(str(obligation_view["obligation_id"])):
            if ref.status == ReferralStatus.OPEN:
                reasons.append(PendingReason.OPEN_REFERRAL)
        companion_id = None
        if self._companion_pending:
            companion_id = self._companion_pending(str(obligation_view["obligation_id"]))
        if companion_id:
            reasons.append(PendingReason.AWAITING_PATIENT_RESPONSE)
        return reasons

    def build_work_items(self) -> List[TeamWorkItem]:
        obligations = self._follow_up._repo.list_obligations()  # noqa: SLF001
        items: List[TeamWorkItem] = []
        coverage = resolve_covering_actor(self._dept, at=self._now())
        covering = str(coverage["covering_actor_id"])
        for ob in obligations:
            if ob.policy_id != self._dept.follow_up_policy_id:
                continue
            if ob.status == ObligationStatus.CLOSED:
                continue
            view = self._follow_up._obligation_view(ob)  # noqa: SLF001
            meta = self._team_repo.get_meta(ob.obligation_id) or {}
            source_id = str(meta.get("source_id") or "")
            reasons = self._classify_obligation(view, covering_actor_id=covering)
            urgency = meta.get("recorded_urgency")
            rank, explanation = build_priority_explanation(
                reasons=reasons,
                recorded_urgency=urgency,
                due_at=view["due_at"],
                covering_actor_id=covering,
            )
            open_ref = next(
                (r for r in self._team_repo.list_referrals_for_obligation(ob.obligation_id) if r.status == ReferralStatus.OPEN),
                None,
            )
            companion_id = self._companion_pending(ob.obligation_id) if self._companion_pending else None
            items.append(
                TeamWorkItem(
                    work_item_id=f"{ob.obligation_id}:team",
                    obligation_id=ob.obligation_id,
                    patient_id=ob.patient_id,
                    source_id=source_id,
                    accountable_owner_id=ob.accountable_owner_id,
                    covering_actor_id=covering,
                    pending_reasons=reasons,
                    due_at=view["due_at"],
                    why_open=view["why_open"],
                    recorded_urgency=urgency,
                    priority_rank=rank,
                    priority_explanation=explanation,
                    referral_id=open_ref.referral_id if open_ref else None,
                    companion_request_id=companion_id,
                    obligation_revision=ob.revision,
                    obligation_status=ob.status.value,
                )
            )
        return sort_work_items(items)

    def team_inbox_for_principal(self, principal: Any) -> Dict[str, Any]:
        self._require_team_grant(principal.actor_id)
        coverage = resolve_covering_actor(self._dept, at=self._now())
        items = [i.to_dict() for i in self.build_work_items()]
        filtered = [
            i
            for i in items
            if filter_work_item_for_principal(i, principal=principal, policy=self._dept, at=self._now())
        ]
        by_actor: Dict[str, int] = {}
        for member in self._dept.team_members:
            by_actor[member] = sum(
                1 for i in filtered if i.get("covering_actor_id") == member or i.get("accountable_owner_id") == member
            )
        return {
            "department_id": self._dept.department_id,
            "department_name": self._dept.department_name,
            "responsible_team_id": self._dept.responsible_team_id,
            "primary_reviewer_actor_id": self._dept.primary_reviewer_actor_id,
            "coverage": coverage,
            "items": filtered,
            "counts": workload_counts(filtered),
            "workload_by_team_member": by_actor,
            "viewer_id": principal.actor_id,
            "designated_clinical_urgency_reviewer": self._dept.primary_reviewer_actor_id,
        }

    def process_due_escalations(self, *, worker_id: str) -> Dict[str, Any]:
        """Drain durable milestones — one effective escalation per milestone; safe for concurrent workers."""
        processed: List[Dict[str, Any]] = []
        for milestone in self._team_repo.list_due_milestones(self._now_iso()):
            escalation_id = str(uuid4())
            applied = self._team_repo.mark_milestone_applied(
                milestone.obligation_id,
                milestone.milestone_id,
                applied_at=self._now_iso(),
                escalation_id=escalation_id,
            )
            if not applied:
                continue
            obligation = self._follow_up._repo.get_obligation(milestone.obligation_id)  # noqa: SLF001
            if obligation is None or obligation.status == ObligationStatus.CLOSED:
                continue
            coverage = resolve_covering_actor(self._dept, at=self._now())
            target = coverage["covering_actor_id"]
            if self._dept.escalation_milestones and self._dept.raw.get("escalation", {}).get("keep_within_team", True):
                if target not in self._dept.team_members:
                    target = self._dept.primary_reviewer_actor_id
            meta = self._team_repo.get_meta(milestone.obligation_id) or {}
            meta["last_escalation_milestone"] = milestone.milestone_id
            meta["recorded_urgency"] = milestone.urgency_label
            meta.setdefault("escalation_milestone_ids", []).append(milestone.milestone_id)
            self._team_repo.upsert_meta(milestone.obligation_id, meta)
            detail = {
                "milestone_id": milestone.milestone_id,
                "escalation_id": escalation_id,
                "worker_id": worker_id,
                "routed_to_actor_id": target,
                "accountable_owner_id": obligation.accountable_owner_id,
                "urgency_label": milestone.urgency_label,
            }
            self._team_repo.append_transition(
                TeamInboxTransition(
                    transition_id=str(uuid4()),
                    obligation_id=milestone.obligation_id,
                    kind=TeamInboxTransitionKind.TIME_ESCALATION,
                    actor_id="system",
                    occurred_at=self._now_iso(),
                    detail=detail,
                )
            )
            processed.append(detail)
        return {"processed": len(processed), "escalations": processed}

    def record_coverage_handoff(self, *, actor_id: str, obligation_id: str) -> Dict[str, Any]:
        self._require_team_grant(actor_id)
        coverage = resolve_covering_actor(self._dept, at=self._now())
        transition = TeamInboxTransition(
            transition_id=str(uuid4()),
            obligation_id=obligation_id,
            kind=TeamInboxTransitionKind.COVERAGE_HANDOFF,
            actor_id=actor_id,
            occurred_at=self._now_iso(),
            detail=coverage,
        )
        self._team_repo.append_transition(transition)
        obligation = self._follow_up._repo.get_obligation(obligation_id)  # noqa: SLF001
        accountable = obligation.accountable_owner_id if obligation else None
        return {
            "coverage": coverage,
            "accountable_owner_id": accountable,
            "handoff_recorded": True,
        }


def build_follow_up_team_inbox_service(
    *,
    db_path: str = ":memory:",
    department_policy: Optional[DepartmentInboxPolicy] = None,
    clock: Optional[Clock] = None,
    companion_pending_for_obligation: CompanionPendingFn = None,
) -> FollowUpTeamInboxService:
    from src.medical.follow_up.service import build_follow_up_service

    follow_up = build_follow_up_service(db_path=db_path, clock=clock)
    team_repo = TeamInboxRepository(db_path=db_path)
    dept = department_policy or DepartmentInboxPolicy.load()
    return FollowUpTeamInboxService(
        follow_up=follow_up,
        team_repo=team_repo,
        department_policy=dept,
        clock=clock,
        companion_pending_for_obligation=companion_pending_for_obligation,
    )


def _team_inbox_db_path() -> str:
    import os
    from pathlib import Path

    override = (os.environ.get("S3M_MEDX_FOLLOW_UP_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/follow_up_inbox.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


@lru_cache(maxsize=1)
def get_follow_up_team_inbox_service() -> FollowUpTeamInboxService:
    from src.medical.follow_up.service import get_follow_up_inbox_service

    follow_up = get_follow_up_inbox_service()
    team_repo = TeamInboxRepository(db_path=_team_inbox_db_path())
    return FollowUpTeamInboxService(
        follow_up=follow_up,
        team_repo=team_repo,
        department_policy=DepartmentInboxPolicy.load(),
        companion_pending_for_obligation=None,
    )