"""Reuse lifecycle decisions on replay, exports, workers, and producer snapshot boundaries."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.medical.access_lifecycle.consent_enforcement import decide as decide_consent_purpose
from src.medical.access_lifecycle.consent_models import ConsentDecision
from src.medical.access_lifecycle.models import AccessCheckContext, CheckSurface
from src.medical.access_lifecycle.service import MedxAccessLifecycleService
from src.medical.case.replay import MedxCaseReplayService
from src.medical.research.authz import ResearchAuthorizationError, ResearchPurposeGrant
from src.medical.research.models import ValidationFailureCode
from src.medical.workflow.principal import MedxWorkflowPrincipal


def decide(
    principal: MedxWorkflowPrincipal,
    patient_ref: str,
    category: str,
    purpose: str,
) -> ConsentDecision:
    """Platform consent hook — patient-controlled category and purpose enforcement."""
    return decide_consent_purpose(principal, patient_ref, category, purpose)


def replay_checkpoint_with_lifecycle(
    replay: MedxCaseReplayService,
    lifecycle: MedxAccessLifecycleService,
    *,
    principal: MedxWorkflowPrincipal,
    checkpoint_id: str,
    patient_id: str,
    use_cache: bool = True,
) -> Dict[str, Any]:
    open_ctx = AccessCheckContext(
        surface=CheckSurface.CHECKPOINT_OPEN,
        patient_id=patient_id,
        checkpoint_id=checkpoint_id,
        action="read",
        purpose="direct_patient_care",
    )
    open_decision = lifecycle.evaluate(principal, open_ctx)
    open_decision.require_allowed()
    grants = lifecycle.viewer_grants(principal, patient_id=patient_id)
    payload = replay.snapshot_at_checkpoint(checkpoint_id, grants, use_cache=use_cache)
    release = lifecycle.revalidate_before_visible(
        principal,
        AccessCheckContext(
            surface=CheckSurface.PROJECTION,
            patient_id=patient_id,
            checkpoint_id=checkpoint_id,
            action="read",
        ),
        cached_fence=open_decision.grant_revision,
    )
    release.require_allowed()
    return {**payload, "access_decision": release.to_public_dict()}


def assert_snapshot_reuse(
    lifecycle: MedxAccessLifecycleService,
    *,
    principal: MedxWorkflowPrincipal,
    patient_id: str,
    source_id: str,
    snapshot_id: str,
    purpose: str,
) -> None:
    decision = lifecycle.evaluate(
        principal,
        AccessCheckContext(
            surface=CheckSurface.SNAPSHOT_REUSE,
            patient_id=patient_id,
            source_id=source_id,
            snapshot_id=snapshot_id,
            purpose=purpose,
            action="import",
        ),
    )
    decision.require_allowed()


def assert_export_release(
    lifecycle: MedxAccessLifecycleService,
    *,
    principal: MedxWorkflowPrincipal,
    export_run_id: str,
    purpose: str,
) -> None:
    decision = lifecycle.evaluate(
        principal,
        AccessCheckContext(
            surface=CheckSurface.EXPORT_RELEASE,
            export_run_id=export_run_id,
            purpose=purpose,
            action="export",
        ),
    )
    decision.require_allowed()


def assert_worker_resume(
    lifecycle: MedxAccessLifecycleService,
    *,
    principal: MedxWorkflowPrincipal,
    job_id: str,
    grant_id: str,
    bound_revision: int,
    purpose: str,
) -> None:
    if lifecycle.inflight_stale(surface=CheckSurface.WORKER_RESUME, resource_id=job_id, grant_id=grant_id):
        raise ResearchAuthorizationError(ValidationFailureCode.EXPIRED_STUDY_APPROVAL.value)
    decision = lifecycle.evaluate(
        principal,
        AccessCheckContext(
            surface=CheckSurface.WORKER_RESUME,
            job_id=job_id,
            grant_id=grant_id,
            bound_grant_revision=bound_revision,
            purpose=purpose,
            action="research_run",
        ),
    )
    decision.require_allowed()


def merge_research_grant_check(
    lifecycle: MedxAccessLifecycleService,
    *,
    principal: MedxWorkflowPrincipal,
    grant: ResearchPurposeGrant,
    surface: CheckSurface,
    resource_id: str,
) -> None:
    """Research workspace keeps purpose grants; lifecycle adds a second fence."""
    grant.require_active()
    lifecycle.bind_inflight(surface=surface, resource_id=resource_id, grant_revision=1)
    decision = lifecycle.evaluate(
        principal,
        AccessCheckContext(
            surface=surface,
            grant_id=f"grant-synth-research-cohort",
            purpose=grant.study_purpose.value,
            action="research_run" if surface == CheckSurface.WORKER_RESUME else "export",
            export_run_id=resource_id if surface == CheckSurface.EXPORT_RELEASE else None,
            job_id=resource_id if surface == CheckSurface.WORKER_RESUME else None,
        ),
    )
    if not decision.allowed and principal.actor_id != grant.approved_by:
        raise ResearchAuthorizationError(
            decision.reason_codes[0] if decision.reason_codes else "lifecycle_denied"
        )