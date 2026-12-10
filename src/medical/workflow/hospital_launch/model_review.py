"""Hospital workbench model draft read model — provenance chips and citation anchors."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, List

from fastapi import HTTPException

from src.medical.model_governance.locale import layout_direction, workbench_ui_strings
from src.medical.model_governance.provenance import enrich_route_decision_proposals
from src.medical.synthetic_case.constants import DEMO06_PATIENT_ID
from src.medical.workflow.demo_change_brief_bridge import _fields_from_report_body, demo_patient_id
from src.medical.workflow.hospital_launch.models import VerifiedLaunchContext
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.review_factory import get_demo_specialist_review_service
from src.medical.workflow.demo_constants import IMAGING_RECORD_ID
from src.medical.workflow.seed_demo import body_after_material_amendment
from src.medical.workflow.specialist_review_service import STABLE_ROUTE_DECISION_ID


def principal_for_hospital_model_review(principal: MedxWorkflowPrincipal) -> MedxWorkflowPrincipal:
    """Hospital launch grants demo06 id; workflow route decisions bind to seeded synthetic patient."""
    workflow_patient = demo_patient_id()
    if principal.allows_patient(workflow_patient):
        return principal
    merged = set(principal.patient_grants) | {workflow_patient}
    return replace(principal, patient_grants=frozenset(merged))


def _ensure_demo_route_decision() -> None:
    """Materialize disagreeing specialist proposals when demo DB was seeded without amendment flow."""
    svc = get_demo_specialist_review_service()
    proposals = svc.store.list_proposals_for_route(STABLE_ROUTE_DECISION_ID)
    if proposals:
        return
    patient_id = demo_patient_id()
    latest = svc.store.get_latest_source_revision(patient_id, IMAGING_RECORD_ID)
    if latest is None:
        return
    from src.medical.workflow.demo_change_brief_bridge import record_demo_report_amendment_in_change_brief

    new_body = body_after_material_amendment()
    cb_result = record_demo_report_amendment_in_change_brief(
        prior_body=new_body,
        new_body=new_body,
        amendment_id="hospital-workbench-bootstrap-amendment",
    )
    svc.ensure_disagreement_for_material_amendment(
        change_amendment_id=str(cb_result["amendment_id"]),
        demo_amendment_id="hospital-workbench-bootstrap-amendment",
        demo_impact_id=None,
        evidence_revision_id=str(cb_result["revision_id"]),
        source_fields=_fields_from_report_body(new_body),
    )
def hospital_workbench_model_review_view(
    *,
    principal: MedxWorkflowPrincipal,
    ctx: VerifiedLaunchContext,
    language: str = "en",
) -> Dict[str, Any]:
    if not principal.allows_patient(ctx.patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")
    lang = (language or "en").strip().lower()[:2]
    ui = workbench_ui_strings(lang)
    if ctx.patient_id == DEMO06_PATIENT_ID:
        _ensure_demo_route_decision()
    review_principal = principal_for_hospital_model_review(principal)
    svc = get_demo_specialist_review_service()
    try:
        view = svc.route_decision_view(
            principal=review_principal,
            route_decision_id=STABLE_ROUTE_DECISION_ID,
            include_restricted=False,
        )
    except HTTPException as exc:
        if exc.status_code == 404:
            return {
                "integrated": False,
                "route_decision_id": STABLE_ROUTE_DECISION_ID,
                "items": [],
                "disagreement": False,
                "ui_strings": ui,
                "layout_direction": layout_direction(lang),
                "language": lang,
            }
        raise
    generated_at = None
    route_row = svc.store.get_route_decision(STABLE_ROUTE_DECISION_ID)
    if route_row and route_row.get("updated_at"):
        generated_at = str(route_row["updated_at"])
    proposals = enrich_route_decision_proposals(
        list(view.get("proposals") or []),
        generated_at=generated_at,
    )
    report_passages = _collect_report_passages(proposals)
    evidence_rev = view.get("current_evidence_revision_id")
    if not evidence_rev and proposals:
        evidence_rev = proposals[0].get("pinned_evidence_revision_id")
    return {
        "integrated": True,
        "synthetic_label": "SYNTHETIC_HOSPITAL_MODEL_REVIEW",
        "route_decision_id": STABLE_ROUTE_DECISION_ID,
        "status": view.get("status"),
        "disagreement": bool(view.get("disagreement")),
        "current_evidence_revision_id": evidence_rev,
        "items": proposals,
        "report_passages": report_passages,
        "ui_strings": ui,
        "layout_direction": layout_direction(lang),
        "language": lang,
    }


def _collect_report_passages(proposals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []
    for proposal in proposals:
        for passage in proposal.get("passages") or []:
            if passage.get("restricted"):
                continue
            text = str(passage.get("passage") or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            out.append(
                {
                    "field_path": passage.get("field_path"),
                    "passage": text,
                    "proposal_id": proposal.get("candidate_id"),
                }
            )
    return out