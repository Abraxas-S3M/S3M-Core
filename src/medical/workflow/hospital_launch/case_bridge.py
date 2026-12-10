"""Correlate hospital launch sessions with the authoritative demo06 synthetic case."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from src.medical.synthetic_case.service import SyntheticCaseService

from fastapi import HTTPException

from src.medical.case.authz import MedxViewerGrants
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.service import get_medx_case_store
from src.medical.follow_up.service import get_follow_up_inbox_service
from src.medical.patient_companion.service import get_patient_companion_service
from src.medical.synthetic_case.baseline import demo06_fixture_versions
from src.medical.synthetic_case.constants import (
    DEMO06_CASE_ID,
    DEMO06_PATIENT_ID,
    DEMO06_SOURCE_ADAPTER,
    WORKFLOW_FINDING_ID,
)
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.workflow.access import follow_up_obligation_for_principal, require_source
from src.medical.workflow.hospital_launch.models import VerifiedLaunchContext
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _latest_mapped_external_id(
    svc: "SyntheticCaseService", *, logical_role: str, store_prefix: str
) -> Optional[str]:
    rows = svc._handoff.connection().execute(  # noqa: SLF001 — identifier map correlation
        """
        SELECT external_id FROM synthetic_case_identifier_map
        WHERE case_id=? AND logical_role=? AND store_name LIKE ?
        ORDER BY updated_at DESC LIMIT 1;
        """,
        (DEMO06_CASE_ID, logical_role, f"{store_prefix}%"),
    ).fetchone()
    return str(rows["external_id"]) if rows else None


def demo06_correlation(*, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext) -> Dict[str, Any]:
    """Stable ids, fixture digests, and grant surface for the launched patient when demo06 is active."""
    if ctx.patient_id != DEMO06_PATIENT_ID:
        return {
            "integrated": False,
            "patient_id": ctx.patient_id,
            "reason": "patient_not_demo06_authoritative_case",
        }
    svc = get_synthetic_case_service()
    state = svc.unified_state()
    obligation = state.get("follow_up_obligation") or {}
    ob_id = str(obligation.get("obligation_id") or "") or None
    persistence_key = _latest_mapped_external_id(
        svc,
        logical_role="persistence_source_revision",
        store_prefix="intake:",
    )
    return {
        "integrated": True,
        "case_id": DEMO06_CASE_ID,
        "patient_id": DEMO06_PATIENT_ID,
        "encounter_id": ctx.encounter_id,
        "finding_id": WORKFLOW_FINDING_ID,
        "obligation_id": ob_id,
        "impact_id": state.get("effective_impact_keys"),
        "handoff_pending": state.get("handoff_pending"),
        "fixture_versions": demo06_fixture_versions(),
        "persistence_source_revision_key": persistence_key,
        "principal": {
            "actor_id": principal.actor_id,
            "auth_source": principal.auth_source,
            "patient_grants": sorted(principal.patient_grants),
            "source_grants": sorted(principal.source_grants),
        },
        "services": {
            "synthetic_case": "SyntheticCaseService.unified_state",
            "follow_up_inbox": "FollowUpInboxService.list_inbox",
            "findings": "FindingsWorkflowService.get_finding_detail",
            "case_ledger": "MedxCaseReplayService.current_chart",
        },
    }


def viewer_grants_for_principal(principal: MedxWorkflowPrincipal) -> MedxViewerGrants:
    allowed = set(principal.source_grants)
    if "*" in allowed:
        allowed = {"*"}
    return MedxViewerGrants(role="clinician", source_ids_allowed=allowed, denied_source_ids=set())


def authoritative_timeline(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Dict[str, Any]:
    correlation = demo06_correlation(principal=principal, ctx=ctx)
    events: List[Dict[str, Any]] = [
        {
            "kind": "encounter_context",
            "title": ctx.encounter_display,
            "encounter_id": ctx.encounter_id,
            "site_id": ctx.site_id,
            "patient_id": ctx.patient_id,
        }
    ]
    sources: Dict[str, str] = {"encounter_context": "hospital_launch_session"}
    if correlation.get("integrated"):
        try:
            replay = MedxCaseReplayService(get_medx_case_store())
            chart = replay.current_chart(
                DEMO06_CASE_ID, viewer_grants_for_principal(principal), use_cache=False
            )
            for entry in (chart.get("chart") or {}).get("timeline") or []:
                events.append({"kind": "case_ledger", **entry})
            sources["case_ledger"] = "integrated"
        except KeyError:
            sources["case_ledger"] = "missing_case_events"
        companion = get_patient_companion_service().timeline_entries_for_clinician(
            principal, patient_id=ctx.patient_id
        )
        for entry in companion:
            events.append(entry)
        sources["patient_companion"] = "integrated" if companion else "empty_fixture"
    else:
        sources["case_ledger"] = "not_demo06"
        sources["patient_companion"] = "skipped"
    return {
        "synthetic": True,
        "patient_id": ctx.patient_id,
        "site_id": ctx.site_id,
        "encounter_id": ctx.encounter_id,
        "finding_id": correlation.get("finding_id"),
        "obligation_id": correlation.get("obligation_id"),
        "events": events,
        "correlation": correlation,
        "data_sources": sources,
        "principal_actor": principal.actor_id,
    }


def follow_up_obligation_detail(
    *,
    principal: MedxWorkflowPrincipal,
    ctx: VerifiedLaunchContext,
    obligation_id: str,
) -> Dict[str, Any]:
    correlation = demo06_correlation(principal=principal, ctx=ctx)
    expected = str(correlation.get("obligation_id") or "")
    if correlation.get("integrated") and expected and obligation_id != expected:
        raise HTTPException(
            status_code=404,
            detail="obligation_not_mapped_for_authoritative_case",
        )
    svc = get_follow_up_inbox_service()
    payload = follow_up_obligation_for_principal(
        principal=principal, service=svc, obligation_id=obligation_id
    )
    obligation = payload.get("obligation") or {}
    if str(obligation.get("patient_id") or "") != ctx.patient_id:
        raise HTTPException(status_code=403, detail="obligation_patient_mismatch")
    return {
        "obligation_id": obligation_id,
        "obligation": obligation,
        "correlation": correlation,
        "opened_via": "authoritative_identifier_map" if correlation.get("integrated") else "inbox_only",
    }


def patient_responses_for_session(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Dict[str, Any]:
    companion = get_patient_companion_service()
    items = companion.clinician_list(principal, patient_id=ctx.patient_id)
    return {
        "patient_id": ctx.patient_id,
        "items": items,
        "integration_route": "/api/medx/workflow/hospital-launch/demo/workbench/patient-responses",
        "fixture_only_pilot_track": "/api/medx/workflow/pilot/* (not wired to hospital session)",
        "empty_note": None if items else "Seed patient companion via workflow demo seed + patient contribute actor.",
    }


def assert_source_for_finding_passage(principal: MedxWorkflowPrincipal) -> None:
    """Fail closed when amended imaging passage requires revoked staging adapter grant."""
    require_source(principal, DEMO06_SOURCE_ADAPTER)