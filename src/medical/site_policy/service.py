"""Site policy release operator service — draft, preview, approve, activate, pause, rollback."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from src.medical.site_policy.baseline import (
    baseline_release_family,
    load_baseline_capability_content,
    migration_default,
    seed_site_bindings_with_digests,
    supported_sites,
)
from src.medical.site_policy.capabilities import SitePolicyCapability, normalize_capability
from src.medical.site_policy.diff import coverage_suppression_delta, diff_policy_mappings
from src.medical.site_policy.errors import (
    SitePolicyAuthorizationError,
    SitePolicyConflictError,
    SitePolicyDependencyError,
    SitePolicyStateError,
    SitePolicyValidationError,
)
from src.medical.site_policy.models import (
    ArtifactPolicyPin,
    CapabilityBinding,
    DraftStatus,
    PolicyChangeDraft,
    SiteReleaseReference,
)
from src.medical.site_policy.repository import SitePolicyReleaseRepository
from src.medical.site_policy.resolver import SitePolicyResolver
from src.medical.site_policy.synthetic_inventory import (
    merge_follow_up_obligations,
    tasks_affected_by_capability,
    tasks_for_site,
)
from src.medical.site_policy.validators import policy_ref_for, validate_capability_content
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal

ObligationLister = Callable[[str], List[Dict[str, Any]]]


class SitePolicyReleaseService:
    def __init__(
        self,
        repository: SitePolicyReleaseRepository,
        *,
        obligation_lister: Optional[ObligationLister] = None,
        clock: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self._repo = repository
        self._resolver = SitePolicyResolver(repository)
        self._obligation_lister = obligation_lister
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._repo.seed_baseline_if_empty(seed_site_bindings_with_digests())

    @property
    def resolver(self) -> SitePolicyResolver:
        return self._resolver

    def _now_iso(self) -> str:
        return self._clock().isoformat()

    @staticmethod
    def assert_policy_operator(principal: MedxWorkflowPrincipal, site_ids: List[str]) -> None:
        if MedxCapability.POLICY_ADMIN not in principal.capabilities:
            raise SitePolicyAuthorizationError("medx:policy_admin capability required")
        for site in site_ids:
            if site not in supported_sites():
                raise SitePolicyAuthorizationError(f"site {site!r} not in supported site catalog")

    def release_reference_summary(self, site_id: Optional[str] = None) -> Dict[str, Any]:
        if site_id:
            active = self._repo.get_active_release(site_id)
            return {
                "release_family": baseline_release_family(),
                "site_id": site_id,
                "active": active.to_dict() if active else None,
                "history": self._repo.get_history(site_id, limit=5),
            }
        return {
            "release_family": baseline_release_family(),
            "supported_sites": list(supported_sites()),
            "sites": {
                s.site_id: s.to_dict() for s in self._repo.list_active_releases()
            },
        }

    def create_draft(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        site_ids: List[str],
        capability: str,
        proposed_content: Dict[str, Any],
        migration_rule: Optional[str] = None,
        scheduled_activation_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        cap = normalize_capability(capability)
        self.assert_policy_operator(principal, site_ids)
        merged = dict(load_baseline_capability_content(cap))
        merged.update(dict(proposed_content))
        try:
            digest = validate_capability_content(cap, merged)
        except SitePolicyValidationError as exc:
            raise
        pref = policy_ref_for(cap, merged)
        conflict = self._repo.find_conflicting_draft(site_ids, cap.value)
        if conflict:
            raise SitePolicyConflictError(
                f"draft {conflict.draft_id} already targets {cap.value} for overlapping sites"
            )
        now = self._now_iso()
        draft = PolicyChangeDraft(
            draft_id=str(uuid4()),
            site_ids=list(site_ids),
            capability=cap.value,
            proposed_content=merged,
            status=DraftStatus.DRAFT,
            author_id=principal.actor_id,
            created_at=now,
            updated_at=now,
            content_digest=digest,
            policy_ref=pref,
            migration_rule=migration_rule or migration_default(cap),
            scheduled_activation_at=scheduled_activation_at,
        )
        self._repo.save_draft(draft)
        return {"draft": draft.to_dict()}

    def submit_for_approval(self, draft_id: str, *, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
        draft = self._require_draft(draft_id)
        self.assert_policy_operator(principal, draft.site_ids)
        if draft.status != DraftStatus.DRAFT:
            raise SitePolicyStateError("only draft status may be submitted for approval")
        draft.status = DraftStatus.PENDING_APPROVAL
        draft.updated_at = self._now_iso()
        self._repo.save_draft(draft)
        return {"draft": draft.to_dict()}

    def approve_draft(
        self,
        draft_id: str,
        *,
        principal: MedxWorkflowPrincipal,
        approver_must_differ: bool = True,
    ) -> Dict[str, Any]:
        draft = self._require_draft(draft_id)
        self.assert_policy_operator(principal, draft.site_ids)
        if draft.status != DraftStatus.PENDING_APPROVAL:
            raise SitePolicyStateError("draft must be pending_approval before approve")
        if approver_must_differ and principal.actor_id == draft.author_id:
            raise SitePolicyStateError("approver must differ from draft author (dual control)")
        draft.status = DraftStatus.APPROVED
        draft.approved_by = principal.actor_id
        draft.approved_at = self._now_iso()
        draft.updated_at = draft.approved_at
        self._repo.save_draft(draft)
        return {"draft": draft.to_dict()}

    def preview_draft(
        self,
        draft_id: str,
        *,
        principal: MedxWorkflowPrincipal,
        include_live_obligations: bool = True,
    ) -> Dict[str, Any]:
        draft = self._require_draft(draft_id)
        self.assert_policy_operator(principal, draft.site_ids)
        cap = normalize_capability(draft.capability)
        previews: List[Dict[str, Any]] = []
        for site_id in draft.site_ids:
            before = load_baseline_capability_content(cap)
            active = self._repo.get_active_release(site_id)
            if active and cap.value in active.capabilities:
                binding = active.capabilities[cap.value]
                if binding.policy_content:
                    before = binding.policy_content
            after = dict(draft.proposed_content)
            delta = diff_policy_mappings(before, after)
            tasks = tasks_affected_by_capability(site_id, cap)
            cases_needing_review: List[Dict[str, Any]] = []
            if include_live_obligations and self._obligation_lister and cap == SitePolicyCapability.ACCESS_LIFECYCLE:
                cases_needing_review = merge_follow_up_obligations(site_id, self._obligation_lister(site_id))
            elif cap == SitePolicyCapability.COVERAGE:
                before_k, after_k = coverage_suppression_delta(before, after)
                if after_k > before_k:
                    for task in tasks_for_site(site_id):
                        if task.get("kind") == "research_aggregate":
                            cases_needing_review.append(
                                {
                                    "artifact_kind": "research_task",
                                    "artifact_id": task["task_id"],
                                    "site_id": site_id,
                                    "reason": "suppression_threshold_increased",
                                }
                            )
            previews.append(
                {
                    "site_id": site_id,
                    "capability": cap.value,
                    "policy_ref_before": (active.capabilities.get(cap.value).policy_ref if active else None),
                    "policy_ref_after": draft.policy_ref,
                    "migration_rule": draft.migration_rule,
                    "delta": delta,
                    "tasks_affected": tasks,
                    "cases_needing_review": cases_needing_review,
                }
            )
        snapshot = {"previews": previews, "dry_run": True}
        draft.preview_snapshot = snapshot
        draft.updated_at = self._now_iso()
        self._repo.save_draft(draft)
        return snapshot

    def activate_draft(
        self,
        draft_id: str,
        *,
        principal: MedxWorkflowPrincipal,
        require_approved: bool = True,
        reconcile: bool = False,
    ) -> Dict[str, Any]:
        draft = self._require_draft(draft_id)
        self.assert_policy_operator(principal, draft.site_ids)
        if require_approved and draft.status != DraftStatus.APPROVED:
            raise SitePolicyStateError("unapproved change cannot activate")
        cap = normalize_capability(draft.capability)
        self._validate_dependencies(draft)
        if draft.scheduled_activation_at:
            scheduled = datetime.fromisoformat(draft.scheduled_activation_at.replace("Z", "+00:00"))
            if scheduled > self._clock():
                raise SitePolicyStateError("scheduled activation time not reached")

        draft.status = DraftStatus.ACTIVATING
        draft.updated_at = self._now_iso()
        self._repo.save_draft(draft)

        activated_sites: List[Dict[str, Any]] = []
        try:
            for site_id in draft.site_ids:
                activated_sites.append(
                    self._activate_for_site(site_id, draft, cap, reconcile=reconcile)
                )
        except Exception:
            draft.status = DraftStatus.PENDING_RECONCILIATION
            draft.updated_at = self._now_iso()
            for site_id in draft.site_ids:
                self._repo.save_pending_activation(
                    site_id,
                    draft.draft_id,
                    {"draft_id": draft.draft_id, "failed_at": self._now_iso()},
                )
            self._repo.save_draft(draft)
            raise

        draft.status = (
            DraftStatus.PENDING_RECONCILIATION if reconcile else DraftStatus.ACTIVE
        )
        draft.activation_release_id = activated_sites[0]["release_reference_id"] if activated_sites else None
        draft.updated_at = self._now_iso()
        self._repo.save_draft(draft)
        return {"activated": activated_sites, "draft": draft.to_dict()}

    def _activate_for_site(
        self,
        site_id: str,
        draft: PolicyChangeDraft,
        cap: SitePolicyCapability,
        *,
        reconcile: bool,
    ) -> Dict[str, Any]:
        current = self._repo.get_active_release(site_id)
        if current is None:
            raise SitePolicyStateError(f"no active release for site {site_id}")
        new_caps = dict(current.capabilities)
        new_caps[cap.value] = CapabilityBinding(
            policy_ref=draft.policy_ref,
            content_digest=draft.content_digest,
            policy_content=dict(draft.proposed_content),
        )
        release_id = f"{baseline_release_family()}.{site_id}.{draft.draft_id[:8]}"
        new_release = SiteReleaseReference(
            site_id=site_id,
            release_reference_id=release_id,
            capabilities=new_caps,
            paused=False,
        )
        activated_at = self._now_iso()
        self._repo.save_active_release(new_release, activated_at=activated_at)
        if reconcile:
            self._repo.save_pending_activation(
                site_id,
                draft.draft_id,
                {"release_reference_id": release_id, "queued_at": activated_at},
            )
        else:
            self._repo.clear_pending_activation(site_id, draft.draft_id)

        tasks = tasks_affected_by_capability(site_id, cap)
        return {
            "site_id": site_id,
            "release_reference_id": release_id,
            "capability": cap.value,
            "policy_ref": draft.policy_ref,
            "tasks_affected": tasks,
            "migration_rule": draft.migration_rule,
        }

    def pause_site(self, site_id: str, *, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
        self.assert_policy_operator(principal, [site_id])
        active = self._repo.get_active_release(site_id)
        if active is None:
            raise SitePolicyStateError(f"no active release for {site_id}")
        active.paused = True
        self._repo.save_active_release(active, activated_at=self._now_iso())
        return {"site_id": site_id, "paused": True, "release_reference_id": active.release_reference_id}

    def unpause_site(self, site_id: str, *, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
        self.assert_policy_operator(principal, [site_id])
        active = self._repo.get_active_release(site_id)
        if active is None:
            raise SitePolicyStateError(f"no active release for {site_id}")
        active.paused = False
        self._repo.save_active_release(active, activated_at=self._now_iso())
        return {"site_id": site_id, "paused": False, "release_reference_id": active.release_reference_id}

    def rollback_site(
        self,
        site_id: str,
        *,
        principal: MedxWorkflowPrincipal,
    ) -> Dict[str, Any]:
        """Restore prior release reference for future actions; preserves artifact pins."""
        self.assert_policy_operator(principal, [site_id])
        active = self._repo.get_active_release(site_id)
        if active is None:
            raise SitePolicyStateError(f"no active release for {site_id}")
        prior_id = self._repo.prior_release_reference_id(site_id, active.release_reference_id)
        if not prior_id:
            raise SitePolicyStateError("no prior release to roll back to")
        history = self._repo.get_history(site_id, limit=20)
        prior_body = None
        for row in history:
            if row["release_reference_id"] == prior_id:
                prior_body = row["release"]
                break
        if prior_body is None:
            raise SitePolicyStateError(f"prior release body missing for {prior_id}")
        restored = self._repo._release_from_dict(prior_body)  # noqa: SLF001 — operator rollback path
        restored.rolled_back_from = active.release_reference_id
        restored.paused = False
        self._repo.save_active_release(restored, activated_at=self._now_iso())
        return {
            "site_id": site_id,
            "rolled_back_from": active.release_reference_id,
            "active_release_reference_id": prior_id,
            "note": "decisions under prior effective policy remain pinned on artifacts",
        }

    def pin_artifact_policy(
        self,
        *,
        artifact_kind: str,
        artifact_id: str,
        site_id: str,
        capability: str,
        policy_version_label: str,
    ) -> Dict[str, Any]:
        cap = normalize_capability(capability)
        active = self._repo.get_active_release(site_id)
        if active is None:
            raise SitePolicyStateError(f"no active release for site {site_id}")
        binding = active.capabilities.get(cap.value)
        if binding is None:
            raise SitePolicyStateError(f"capability {cap.value} not bound for site {site_id}")
        pin = ArtifactPolicyPin(
            artifact_kind=artifact_kind,
            artifact_id=artifact_id,
            site_id=site_id,
            release_reference_id=active.release_reference_id,
            capability=cap.value,
            policy_ref=binding.policy_ref,
            policy_version_label=policy_version_label,
            pinned_at=self._now_iso(),
        )
        self._repo.pin_artifact(pin)
        return {"pin": pin.to_dict()}

    def register_replay_checkpoint(
        self,
        checkpoint_id: str,
        *,
        site_id: str,
    ) -> Dict[str, Any]:
        active = self._repo.get_active_release(site_id)
        body = {
            "checkpoint_id": checkpoint_id,
            "site_id": site_id,
            "release_reference_id": active.release_reference_id if active else None,
            "pinned_at": self._now_iso(),
        }
        self._repo.save_replay_checkpoint_policy(checkpoint_id, body)
        return body

    def verify_replay_guard(self, checkpoint_id: str, site_id: str) -> Dict[str, Any]:
        active = self._repo.get_active_release(site_id)
        live_ref = active.release_reference_id if active else ""
        return self._resolver.assert_replay_uses_pinned_policy(
            checkpoint_id=checkpoint_id,
            live_release_reference_id=live_ref,
        )

    def _validate_dependencies(self, draft: PolicyChangeDraft) -> None:
        cap = normalize_capability(draft.capability)
        notes: List[str] = []
        if cap == SitePolicyCapability.EXPORT:
            for site_id in draft.site_ids:
                active = self._repo.get_active_release(site_id)
                cov = active.capabilities.get(SitePolicyCapability.COVERAGE.value) if active else None
                if cov is None:
                    notes.append(f"{site_id}: export requires active coverage binding")
        if notes:
            draft.dependency_notes = notes
            raise SitePolicyDependencyError("; ".join(notes))

    def _require_draft(self, draft_id: str) -> PolicyChangeDraft:
        draft = self._repo.get_draft(draft_id)
        if draft is None:
            raise SitePolicyStateError(f"unknown draft {draft_id}")
        return draft

    def complete_pending_reconciliation(
        self,
        site_id: str,
        draft_id: str,
        *,
        principal: MedxWorkflowPrincipal,
    ) -> Dict[str, Any]:
        self.assert_policy_operator(principal, [site_id])
        pending = self._repo.list_pending_activations(site_id)
        if not any(p["draft_id"] == draft_id for p in pending):
            raise SitePolicyStateError("no pending reconciliation for draft")
        self._repo.clear_pending_activation(site_id, draft_id)
        draft = self._require_draft(draft_id)
        if draft.status == DraftStatus.PENDING_RECONCILIATION:
            draft.status = DraftStatus.ACTIVE
            draft.updated_at = self._now_iso()
            self._repo.save_draft(draft)
        return {"site_id": site_id, "draft_id": draft_id, "reconciliation": "completed"}


def _site_policy_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_SITE_POLICY_DB") or "").strip()
    if override:
        return override
    from pathlib import Path

    path = Path("data/medical/site_policy_release.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def _default_obligation_lister(site_id: str) -> List[Dict[str, Any]]:
    del site_id
    try:
        from src.medical.follow_up.service import get_follow_up_inbox_service

        svc = get_follow_up_inbox_service()
        obligations = svc._repo.list_obligations()  # noqa: SLF001 — operator inventory
        return [
            svc._obligation_view(ob)  # noqa: SLF001
            for ob in obligations
            if ob.status.value in ("open", "pending_transfer")
        ]
    except Exception:
        return []


@lru_cache(maxsize=1)
def get_site_policy_release_service() -> SitePolicyReleaseService:
    repo = SitePolicyReleaseRepository(db_path=_site_policy_db_path())
    return SitePolicyReleaseService(repository=repo, obligation_lister=_default_obligation_lister)


def clear_site_policy_release_service_cache() -> None:
    get_site_policy_release_service.cache_clear()  # type: ignore[attr-defined]