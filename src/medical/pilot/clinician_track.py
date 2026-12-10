"""Clinician rehearsal track on integrated demo06 + specialist arbitration (Prompt 22)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.medical.handoff.radiology_arbitration_fixture import (
    CHECKPOINT,
    SYNTHETIC_BATCH_ID,
    SYNTHETIC_PATIENT,
    build_synthetic_radiology_amendment_batch,
)
from src.medical.handoff.arbitration_service import validated_output_from_dict
from src.medical.synthetic_case.constants import DEMO06_PATIENT_ID, WORKFLOW_FINDING_ID
from src.medical.synthetic_case.service import SyntheticCaseService
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.review_factory import get_workflow_specialist_review_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.fixture_registry import resolve_fixture_principal, MEDX_FIXTURE_DEMO_TOKEN
from src.medical.handoff.arbitration_service import get_evidence_arbitration_service


def pilot_clinician_principal() -> MedxWorkflowPrincipal:
    principal = resolve_fixture_principal("demo-clinician", MEDX_FIXTURE_DEMO_TOKEN)
    if principal is None:
        raise RuntimeError("fixture principal unavailable")
    return principal


class ClinicianTrackRunner:
    def __init__(self, case: Optional[SyntheticCaseService] = None) -> None:
        self._case = case or SyntheticCaseService()

    def run_import_and_specialist_review(self) -> Dict[str, Any]:
        self._case.reset_case()
        original = self._case.import_original_fixture()
        finding = self._case.get_cited_finding()
        revision_id = str(finding["revision_id"])
        review = self._case.record_clinician_review(expected_revision_id=revision_id)
        closed = self._case.close_follow_up_with_evidence()
        checkpoint = self._case.record_pre_amendment_checkpoint()
        amended = self._case.import_amended_fixture()
        inbox = self._case.unified_state()
        obligation_status = (inbox.get("follow_up_obligation") or {}).get("status")

        principal = pilot_clinician_principal()
        outputs, snapshot_keys, task_subjects = build_synthetic_radiology_amendment_batch(
            tenant_id=principal.tenant_id
        )
        arb = get_evidence_arbitration_service()
        reg = arb.register_batch(
            tenant_id=principal.tenant_id,
            patient_id=SYNTHETIC_PATIENT,
            batch_id=SYNTHETIC_BATCH_ID,
            checkpoint=CHECKPOINT,
            outputs=[validated_output_from_dict(o) for o in outputs],
            snapshot_revision_keys=snapshot_keys,
            task_required_subjects=task_subjects,
        )
        run = arb.run_arbitration(
            tenant_id=principal.tenant_id,
            patient_id=SYNTHETIC_PATIENT,
            batch_id=SYNTHETIC_BATCH_ID,
        )
        drafts = arb.list_draft_comparisons(principal=principal, patient_id=SYNTHETIC_PATIENT)

        history = self._case.historical_snapshot_at_checkpoint(str(checkpoint["checkpoint_id"]))
        return {
            "import_original": original.get("import", {}).get("status"),
            "finding_id": WORKFLOW_FINDING_ID,
            "clinician_review": review.get("review_id") or review.get("id"),
            "obligation_closed": closed.get("obligation", {}).get("status"),
            "checkpoint_id": checkpoint["checkpoint_id"],
            "import_amended": amended.get("import", {}).get("status"),
            "obligation_reopened": obligation_status == "open",
            "prior_review_reconstructed": bool(history.get("events")),
            "specialist_arbitration": {
                "registration": reg.get("batch_id"),
                "run_status": run.get("status"),
                "draft_comparisons": len(drafts.get("draft_comparisons") or []),
            },
            "demo06_patient_id": DEMO06_PATIENT_ID,
        }

    def stale_review_guard(self, *, wrong_revision: str) -> Dict[str, Any]:
        from src.medical.workflow.findings_service import get_findings_workflow_service

        principal = self._case.demo_principal()
        svc = get_findings_workflow_service()
        try:
            svc.submit_review(
                principal,
                finding_id=WORKFLOW_FINDING_ID,
                expected_revision_id=wrong_revision,
                decision="accepted",
                reason="stale probe",
                evidence_viewed=[],
            )
            return {"stale_rejected": False}
        except Exception as exc:  # noqa: BLE001 — rehearsal records guard outcome
            from src.medical.pet.errors import MedxPetStaleWriteError

            if isinstance(exc, MedxPetStaleWriteError):
                return {"stale_rejected": True, "detail": str(exc)}
            return {"stale_rejected": "stale" in str(exc).lower(), "detail": str(exc)}

    def specialist_route_decision_probe(self) -> Dict[str, Any]:
        principal = pilot_clinician_principal()
        if not principal.has_capability(MedxCapability.REVIEW):
            return {"available": False, "reason": "missing review capability"}
        svc = get_workflow_specialist_review_service()
        from src.medical.workflow.specialist_review_service import STABLE_ROUTE_DECISION_ID

        try:
            view = svc.route_decision_view(principal=principal, route_decision_id=STABLE_ROUTE_DECISION_ID)
            return {"available": True, "route_decision_id": STABLE_ROUTE_DECISION_ID, "proposals": len(view.get("proposals") or [])}
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "reason": str(exc)}