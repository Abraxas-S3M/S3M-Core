"""Hospital workbench read models — patient and encounter come from verified launch session only."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from src.medical.follow_up.service import get_follow_up_inbox_service
from src.medical.synthetic_case.constants import DEMO06_PATIENT_ID, WORKFLOW_FINDING_ID
from src.medical.workflow.findings_service import get_findings_workflow_service
from src.medical.workflow.hospital_launch.models import VerifiedLaunchContext
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.principal_adapter import to_pet_principal


def _require_patient(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")


def hospital_workbench_home(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Dict[str, Any]:
    _require_patient(principal, ctx.patient_id)
    follow_up = _follow_up_summary(principal=principal, ctx=ctx)
    finding = _finding_excerpt(principal=principal, ctx=ctx)
    return {
        "synthetic_label": "SYNTHETIC_HOSPITAL_WORKBENCH",
        "site_id": ctx.site_id,
        "encounter": {
            "encounter_id": ctx.encounter_id,
            "display": ctx.encounter_display,
        },
        "patient_id": ctx.patient_id,
        "timeline_hint": "Use timeline route for PET-backed demo06 obligations when patient-demo-06 is active.",
        "follow_up": follow_up,
        "amended_report": finding,
        "deep_links": {
            "multimodal_passage": f"#finding-passage-{ctx.unresolved_finding_id or 'none'}",
            "standalone_medx_demo": "/medx-demo/",
            "return_to_ehr": "/medx-hospital-ehr/",
        },
    }


def hospital_timeline_view(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Dict[str, Any]:
    _require_patient(principal, ctx.patient_id)
    events: List[Dict[str, Any]] = [
        {
            "kind": "encounter_context",
            "title": ctx.encounter_display,
            "encounter_id": ctx.encounter_id,
            "site_id": ctx.site_id,
            "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
        }
    ]
    if ctx.patient_id == DEMO06_PATIENT_ID:
        events.append(
            {
                "kind": "fhir_diagnostic_report",
                "title": "Chest imaging — amended synthetic report",
                "upstream_id": ctx.amended_report_upstream_id,
                "patient_id": ctx.patient_id,
            }
        )
    return {
        "synthetic": True,
        "patient_id": ctx.patient_id,
        "site_id": ctx.site_id,
        "encounter_id": ctx.encounter_id,
        "events": events,
        "principal_actor": principal.actor_id,
    }


def hospital_follow_up_inbox_view(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Dict[str, Any]:
    _require_patient(principal, ctx.patient_id)
    return _follow_up_summary(principal=principal, ctx=ctx)


def hospital_amended_report_view(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Dict[str, Any]:
    _require_patient(principal, ctx.patient_id)
    finding = _finding_excerpt(principal=principal, ctx=ctx)
    if finding is None:
        raise HTTPException(status_code=404, detail="no_amended_report_context_for_encounter")
    return finding


def _follow_up_summary(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Dict[str, Any]:
    inbox = get_follow_up_inbox_service()
    obligations: List[Dict[str, Any]] = []
    try:
        bundle = inbox.list_inbox(
            viewer_id=principal.actor_id,
            role="clinician",
            patient_id=ctx.patient_id,
        )
        obligations = list(bundle.get("items") or [])
    except Exception:
        obligations = []
    unresolved = [o for o in obligations if str(o.get("status")) in {"open", "reopened"}]
    target_id = ctx.unresolved_finding_id or WORKFLOW_FINDING_ID
    matched = next((o for o in unresolved if str(o.get("finding_id")) == target_id), None)
    return {
        "obligations": obligations,
        "unresolved_count": len(unresolved),
        "focused_obligation": matched,
        "finding_id": target_id,
    }


def _finding_excerpt(
    *, principal: MedxWorkflowPrincipal, ctx: VerifiedLaunchContext
) -> Optional[Dict[str, Any]]:
    finding_id = ctx.unresolved_finding_id or WORKFLOW_FINDING_ID
    if ctx.patient_id != DEMO06_PATIENT_ID:
        return None
    svc = get_findings_workflow_service()
    try:
        detail = svc.get_finding_detail(to_pet_principal(principal), finding_id=finding_id)
    except Exception:
        return None
    edges = detail.get("edges") or []
    cited = edges[0].get("cited_excerpt") if edges else None
    return {
        "finding_id": finding_id,
        "lifecycle_state": detail.get("lifecycle_state"),
        "cited_passage": cited,
        "amendment_note": "SYNTHETIC amended chest imaging conclusion with pulmonary nodule follow-up.",
        "report_upstream_id": ctx.amended_report_upstream_id,
    }