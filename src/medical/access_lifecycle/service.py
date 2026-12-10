"""Central MEDX access authorization — decisions recorded for audit and reuse."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from functools import lru_cache
from typing import Dict, List, Optional, Set, Tuple
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.access_lifecycle.fixtures import seed_synthetic_site_grants
from src.medical.access_lifecycle.models import (
    AccessAuthorizationDecision,
    AccessAuthorizationError,
    AccessCheckContext,
    CheckSurface,
    GrantKind,
    GrantStatus,
    MedxAccessGrantRevision,
    merge_patient_scopes,
    source_category_for_id,
)
from src.medical.access_lifecycle.policy import load_access_lifecycle_policy, policy_version, reviewer_actor_ids
from src.medical.access_lifecycle.repository import MedxAccessGrantRepository
from src.medical.case.authz import MedxViewerGrants, filter_projection_for_viewer
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal

# In-flight and cached work keyed by (surface, resource_id, grant_revision_fence)
_inflight_grant_fence: Dict[Tuple[str, str], int] = {}
_result_cache_fence: Dict[Tuple[str, str], int] = {}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MedxAccessLifecycleService:
    def __init__(self, repo: MedxAccessGrantRepository | None = None) -> None:
        self._repo = repo or MedxAccessGrantRepository()

    def seed_fixture_site(self) -> Dict[str, str]:
        return seed_synthetic_site_grants(self._repo)

    def effective_grants(self, principal: MedxWorkflowPrincipal) -> List[MedxAccessGrantRevision]:
        grants = self._repo.list_subject_grants(
            tenant_id=principal.tenant_id, subject_actor_id=principal.actor_id
        )
        now = _utc_now()
        out: List[MedxAccessGrantRevision] = []
        for grant in grants:
            if grant.is_effective_at(now):
                out.append(grant)
        if principal.access_grant_ids:
            allowed_ids = set(principal.access_grant_ids)
            out = [g for g in out if g.grant_id in allowed_ids]
        return out

    def evaluate(
        self,
        principal: MedxWorkflowPrincipal,
        ctx: AccessCheckContext,
        *,
        record_audit: bool = True,
    ) -> AccessAuthorizationDecision:
        policy = load_access_lifecycle_policy()
        grants = self.effective_grants(principal)
        now = _utc_now()
        reasons: List[str] = []
        matched: Optional[MedxAccessGrantRevision] = None

        if ctx.surface == CheckSurface.ADMIN_AUDIT_VIEW and self._auditor_may_view(
            principal, ctx.surface
        ):
            decision = AccessAuthorizationDecision(
                allowed=True,
                grant_id=None,
                grant_revision=None,
                surface=ctx.surface,
                reason_codes=[],
                decision_basis={"mode": "audit_reviewer"},
                evaluated_at=now,
                actor_id=principal.actor_id,
                policy_version=policy_version(),
            )
            if record_audit:
                self._repo.record_decision(decision, tenant_id=principal.tenant_id)
            return decision

        if ctx.grant_id:
            head = self._repo.latest_revision(ctx.grant_id)
            if head is None:
                reasons.append("grant_unknown")
            else:
                matched = head
                if ctx.bound_grant_revision is not None and head.revision != ctx.bound_grant_revision:
                    reasons.append("grant_revision_stale")
                if head.subject_actor_id != principal.actor_id and not self._auditor_may_view(
                    principal, ctx.surface
                ):
                    reasons.append("grant_subject_mismatch")
                if not head.is_effective_at(now):
                    reasons.append("grant_not_effective")
        elif grants:
            matched = self._select_grant(grants, ctx, reasons)
        elif principal.access_grant_ids:
            for gid in sorted(principal.access_grant_ids):
                head = self._repo.latest_revision(gid)
                if head is not None:
                    matched = head
                    break
            if matched is None:
                reasons.append("bound_grant_missing")
        else:
            return self._principal_only_decision(principal, ctx, record_audit=record_audit)

        if matched and not reasons:
            reasons.extend(self._grant_constraint_checks(principal, matched, ctx))

        allowed = matched is not None and not reasons
        basis = {
            "policy_id": policy.get("policy_id"),
            "policy_version": policy.get("policy_version"),
            "surface": ctx.surface.value,
            "checkpoint_id": ctx.checkpoint_id,
            "snapshot_id": ctx.snapshot_id,
            "export_run_id": ctx.export_run_id,
            "job_id": ctx.job_id,
        }
        if matched:
            basis["grant"] = matched.to_public_dict()

        decision = AccessAuthorizationDecision(
            allowed=allowed,
            grant_id=matched.grant_id if matched else ctx.grant_id,
            grant_revision=matched.revision if matched else None,
            surface=ctx.surface,
            reason_codes=reasons,
            decision_basis=basis,
            evaluated_at=now,
            actor_id=principal.actor_id,
            policy_version=policy_version(),
        )
        if record_audit:
            self._repo.record_decision(decision, tenant_id=principal.tenant_id)
        return decision

    def _principal_only_decision(
        self,
        principal: MedxWorkflowPrincipal,
        ctx: AccessCheckContext,
        *,
        record_audit: bool,
    ) -> AccessAuthorizationDecision:
        """When no lifecycle grants are configured, preserve legacy principal enforcement."""
        reasons: List[str] = []
        if ctx.patient_id and not principal.allows_patient(ctx.patient_id):
            reasons.append("principal_patient_denied")
        if ctx.source_id and not principal.allows_source(ctx.source_id):
            reasons.append("principal_source_denied")
        if ctx.action == "export" and not principal.has_capability(MedxCapability.READ):
            reasons.append("capability_denied")
        allowed = not reasons
        decision = AccessAuthorizationDecision(
            allowed=allowed,
            grant_id=None,
            grant_revision=None,
            surface=ctx.surface,
            reason_codes=reasons,
            decision_basis={"mode": "principal_only"},
            evaluated_at=_utc_now(),
            actor_id=principal.actor_id,
            policy_version=policy_version(),
        )
        if record_audit:
            self._repo.record_decision(decision, tenant_id=principal.tenant_id)
        return decision

    def lifecycle_enabled_for(self, principal: MedxWorkflowPrincipal) -> bool:
        if principal.access_grant_ids and any(
            self._repo.latest_revision(gid) is not None for gid in principal.access_grant_ids
        ):
            return True
        return bool(
            self._repo.list_subject_grants(
                tenant_id=principal.tenant_id, subject_actor_id=principal.actor_id
            )
        )

    def _auditor_may_view(self, principal: MedxWorkflowPrincipal, surface: CheckSurface) -> bool:
        if surface != CheckSurface.ADMIN_AUDIT_VIEW:
            return False
        return principal.actor_id in reviewer_actor_ids() or principal.has_capability(
            MedxCapability.REVIEW
        )

    def _select_grant(
        self,
        grants: List[MedxAccessGrantRevision],
        ctx: AccessCheckContext,
        reasons: List[str],
    ) -> Optional[MedxAccessGrantRevision]:
        candidates = list(grants)
        if ctx.purpose:
            candidates = [g for g in candidates if g.allowed_purpose == ctx.purpose]
        if ctx.action:
            candidates = [g for g in candidates if ctx.action in g.permitted_actions]
        if ctx.patient_id:
            candidates = [g for g in candidates if g.allows_patient(ctx.patient_id or "")]
        if not candidates:
            reasons.append("no_matching_grant")
            return None
        if len(candidates) > 1:
            candidates.sort(key=lambda g: g.revision, reverse=True)
        return candidates[0]

    def _grant_constraint_checks(
        self,
        principal: MedxWorkflowPrincipal,
        grant: MedxAccessGrantRevision,
        ctx: AccessCheckContext,
    ) -> List[str]:
        reasons: List[str] = []
        if ctx.patient_id and not grant.allows_patient(ctx.patient_id):
            reasons.append("patient_scope_denied")
        if ctx.patient_id and not principal.allows_patient(ctx.patient_id):
            reasons.append("principal_patient_denied")
        if ctx.source_id:
            category = ctx.source_category or source_category_for_id(ctx.source_id)
            if not grant.allows_source_category(category):
                reasons.append("source_category_denied")
            if not principal.allows_source(ctx.source_id):
                reasons.append("principal_source_denied")
        if ctx.purpose and grant.allowed_purpose != ctx.purpose:
            reasons.append("purpose_denied")
        if ctx.action and ctx.action not in grant.permitted_actions:
            reasons.append("action_denied")
        if grant.status in (GrantStatus.REVOKED, GrantStatus.EXPIRED):
            reasons.append(f"grant_{grant.status.value}")
        return reasons

    def viewer_grants(self, principal: MedxWorkflowPrincipal, *, patient_id: str) -> MedxViewerGrants:
        grants = self.effective_grants(principal)
        role = "clinician"
        if any(g.grant_kind == GrantKind.RESEARCH_PURPOSE for g in grants):
            role = "researcher"
        if principal.actor_id in reviewer_actor_ids():
            role = "auditor"
        allowed: Set[str] = set()
        denied: Set[str] = set()
        for grant in grants:
            if not grant.allows_patient(patient_id):
                continue
            for cat in grant.source_categories:
                allowed.update(_category_to_source_ids(cat))
        for grant in grants:
            if grant.status == GrantStatus.REVOKED:
                for cat in grant.source_categories:
                    denied.update(_category_to_source_ids(cat))
        if not allowed and principal.source_grants:
            allowed = {s for s in principal.source_grants if s != "*"}
        revoked_from_principal = set()
        all_sources = {"src-lab", "src-guideline", "src-radiology", "src-vitals"}
        if principal.source_grants != frozenset({"*"}):
            revoked_from_principal = all_sources - set(principal.source_grants)
        denied.update(revoked_from_principal)
        return MedxViewerGrants(role=role, source_ids_allowed=allowed, denied_source_ids=denied)

    def narrow_grant(
        self,
        *,
        grant_id: str,
        issuer_actor_id: str,
        remove_source_categories: Optional[Set[str]] = None,
        remove_actions: Optional[Set[str]] = None,
        decision_basis: Optional[Dict[str, object]] = None,
    ) -> MedxAccessGrantRevision:
        current = self._repo.latest_revision(grant_id)
        if current is None:
            raise AccessAuthorizationError("grant_unknown")
        categories = set(current.source_categories)
        actions = set(current.permitted_actions)
        if remove_source_categories:
            categories -= set(remove_source_categories)
        if remove_actions:
            actions -= set(remove_actions)
        revised = MedxAccessGrantRevision(
            grant_id=current.grant_id,
            revision=current.revision + 1,
            grant_kind=current.grant_kind,
            tenant_id=current.tenant_id,
            site_id=current.site_id,
            subject_actor_id=current.subject_actor_id,
            patient_scope=current.patient_scope,
            source_categories=frozenset(categories),
            allowed_purpose=current.allowed_purpose,
            permitted_actions=frozenset(actions),
            issuer_actor_id=issuer_actor_id,
            effective_from=_utc_now(),
            effective_until=current.effective_until,
            status=GrantStatus.NARROWED,
            decision_basis=dict(decision_basis or {"basis": "administrative_narrowing"}),
            recorded_at=_utc_now(),
            supersedes_revision=current.revision,
        )
        self._repo.append_revision(revised)
        self._invalidate_caches_for_grant(grant_id, revised.revision)
        return revised

    def revoke_grant(
        self,
        *,
        grant_id: str,
        issuer_actor_id: str,
        decision_basis: Optional[Dict[str, object]] = None,
    ) -> MedxAccessGrantRevision:
        current = self._repo.latest_revision(grant_id)
        if current is None:
            raise AccessAuthorizationError("grant_unknown")
        revised = replace(
            current,
            revision=current.revision + 1,
            status=GrantStatus.REVOKED,
            permitted_actions=frozenset(),
            issuer_actor_id=issuer_actor_id,
            recorded_at=_utc_now(),
            effective_from=_utc_now(),
            decision_basis=dict(decision_basis or {"basis": "revocation"}),
            supersedes_revision=current.revision,
        )
        self._repo.append_revision(revised)
        self._invalidate_caches_for_grant(grant_id, revised.revision)
        return revised

    def expire_grant(self, grant_id: str) -> Optional[MedxAccessGrantRevision]:
        current = self._repo.latest_revision(grant_id)
        if current is None or current.status == GrantStatus.EXPIRED:
            return current
        revised = replace(
            current,
            revision=current.revision + 1,
            status=GrantStatus.EXPIRED,
            permitted_actions=frozenset(),
            recorded_at=_utc_now(),
            effective_until=_utc_now(),
            decision_basis={**current.decision_basis, "basis": "automatic_expiration"},
            supersedes_revision=current.revision,
        )
        self._repo.append_revision(revised)
        self._invalidate_caches_for_grant(grant_id, revised.revision)
        return revised

    def admin_site_view(self, *, tenant_id: str, site_id: str) -> Dict[str, object]:
        grants = self._repo.list_site_grants(tenant_id=tenant_id, site_id=site_id)
        decisions = self._repo.recent_decisions(tenant_id=tenant_id, limit=25)
        return {
            "site_id": site_id,
            "tenant_id": tenant_id,
            "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
            "effective_grants": [g.to_public_dict() for g in grants if g.status != GrantStatus.REVOKED],
            "revoked_grants": [g.to_public_dict() for g in grants if g.status == GrantStatus.REVOKED],
            "recent_decisions": decisions,
            "policy_version": policy_version(),
        }

    def bind_inflight(self, *, surface: CheckSurface, resource_id: str, grant_revision: int) -> None:
        _inflight_grant_fence[(surface.value, resource_id)] = grant_revision

    def inflight_stale(self, *, surface: CheckSurface, resource_id: str, grant_id: str) -> bool:
        bound = _inflight_grant_fence.get((surface.value, resource_id))
        if bound is None:
            return False
        head = self._repo.latest_revision(grant_id)
        return head is None or head.revision != bound

    def revalidate_before_visible(
        self,
        principal: MedxWorkflowPrincipal,
        ctx: AccessCheckContext,
        cached_fence: Optional[int],
    ) -> AccessAuthorizationDecision:
        decision = self.evaluate(principal, ctx, record_audit=True)
        if not decision.allowed:
            return decision
        if cached_fence is not None and decision.grant_revision != cached_fence:
            return replace(
                decision,
                allowed=False,
                reason_codes=list(decision.reason_codes) + ["cached_grant_revision_stale"],
            )
        if ctx.grant_id and ctx.snapshot_id:
            key = (ctx.surface.value, ctx.snapshot_id)
            prior = _result_cache_fence.get(key)
            if prior is not None and prior != decision.grant_revision:
                return replace(
                    decision,
                    allowed=False,
                    reason_codes=list(decision.reason_codes) + ["result_cache_grant_stale"],
                )
            _result_cache_fence[key] = decision.grant_revision or 0
        return decision

    def filtered_projection(
        self,
        principal: MedxWorkflowPrincipal,
        projection: Dict[str, object],
        *,
        patient_id: str,
        surface: CheckSurface,
    ) -> Tuple[Dict[str, object], AccessAuthorizationDecision]:
        decision = self.evaluate(
            principal,
            AccessCheckContext(surface=surface, patient_id=patient_id, action="read"),
        )
        decision.require_allowed()
        grants = self.viewer_grants(principal, patient_id=patient_id)
        filtered = filter_projection_for_viewer(projection, grants)
        release = self.revalidate_before_visible(
            principal,
            AccessCheckContext(surface=surface, patient_id=patient_id, action="read"),
            cached_fence=decision.grant_revision,
        )
        release.require_allowed()
        return {**filtered, "access_decision": release.to_public_dict()}, release

    def assert_notification_delivery(
        self, principal: MedxWorkflowPrincipal, *, patient_id: str
    ) -> AccessAuthorizationDecision:
        decision = self.evaluate(
            principal,
            AccessCheckContext(
                surface=CheckSurface.NOTIFICATION_DELIVERY,
                patient_id=patient_id,
                action="read",
            ),
        )
        decision.require_allowed()
        return decision

    def _invalidate_caches_for_grant(self, grant_id: str, revision: int) -> None:
        to_drop = [k for k, _ in list(_result_cache_fence.items()) if grant_id in str(k)]
        for key in to_drop:
            _result_cache_fence.pop(key, None)
        to_drop_inf = [k for k, v in list(_inflight_grant_fence.items()) if v < revision]
        for key in to_drop_inf:
            _inflight_grant_fence.pop(key, None)


def _category_to_source_ids(category: str) -> Set[str]:
    mapping = {
        "clinical_documentation": {"medplum", "synthea", "src-guideline"},
        "laboratory": {"src-lab", "synthetic-reference-lab"},
        "imaging": {"ohif", "src-radiology", "monai"},
        "genomics": {
            "synthetic-curated-germline-panel",
            "synthetic_genomics_lab_a",
            "synthetic_genomics_lab_b",
        },
        "patient_companion": {"medx.patient_companion"},
        "federated_aggregate": set(),
        "wearable": set(),
        "patient_diary": set(),
    }
    return mapping.get(category, set())


@lru_cache(maxsize=1)
def get_medx_access_lifecycle_service() -> MedxAccessLifecycleService:
    return MedxAccessLifecycleService()


def reset_medx_access_lifecycle_service() -> None:
    get_medx_access_lifecycle_service.cache_clear()
    reset_access_lifecycle_cache()