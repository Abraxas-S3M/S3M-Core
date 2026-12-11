"""Demo06 authoritative synthetic case API — single real flow across MEDX stores."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.workflow.change_brief_service import get_medx_change_brief_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.follow_up.service import get_follow_up_inbox_service

synthetic_case_router = APIRouter(prefix="/synthetic-case/demo06", tags=["MEDX Synthetic Case"])


def _follow_up_router() -> FollowUpWorkflowRouter:
    return FollowUpWorkflowRouter(get_follow_up_inbox_service())


@synthetic_case_router.post("/reset")
async def demo06_reset(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_synthetic_case_service().reset_case()


@synthetic_case_router.post("/import/original")
async def demo06_import_original(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_synthetic_case_service().import_original_fixture()


@synthetic_case_router.post("/import/amended")
async def demo06_import_amended(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_synthetic_case_service().import_amended_fixture()


@synthetic_case_router.post("/handoff/process-pending")
async def demo06_process_pending(
    stop_after: Optional[str] = Query(default=None),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_synthetic_case_service().process_pending_handoffs(stop_after=stop_after)


@synthetic_case_router.get("/finding")
async def demo06_finding(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return get_synthetic_case_service().get_cited_finding(actor_id=principal.actor_id)


@synthetic_case_router.post("/reviews")
async def demo06_record_review(
    expected_revision_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return get_synthetic_case_service().record_clinician_review(
        expected_revision_id=expected_revision_id,
        actor_id=principal.actor_id,
    )


@synthetic_case_router.post("/follow-up/close")
async def demo06_close_follow_up(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return get_synthetic_case_service().close_follow_up_with_evidence(actor_id=principal.actor_id)


@synthetic_case_router.post("/checkpoints/pre-amendment")
async def demo06_pre_amendment_checkpoint(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_synthetic_case_service().record_pre_amendment_checkpoint()


@synthetic_case_router.get("/state")
async def demo06_state(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_synthetic_case_service().unified_state()


@synthetic_case_router.get("/change-brief")
async def demo06_change_brief(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.synthetic_case.constants import DEMO06_PATIENT_ID

    return get_medx_change_brief_service().patient_change_brief(
        patient_id=DEMO06_PATIENT_ID,
        reviewer_id=principal.actor_id,
    )


@synthetic_case_router.get("/inbox")
async def demo06_inbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.synthetic_case.constants import DEMO06_PATIENT_ID

    return _follow_up_router().query_inbox(
        {
            "viewer_id": principal.actor_id,
            "role": "clinician",
            "patient_id": DEMO06_PATIENT_ID,
        }
    )


@synthetic_case_router.get("/history/{checkpoint_id}")
async def demo06_history_at_checkpoint(
    checkpoint_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_synthetic_case_service().historical_snapshot_at_checkpoint(checkpoint_id)


@synthetic_case_router.post("/verification/run")
async def demo06_run_verification_checkpoint(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    from src.medical.synthetic_case.verification import MedxCrossFeatureVerification

    return MedxCrossFeatureVerification(get_synthetic_case_service()).run().to_dict()
# MX-03 convention export
router = synthetic_case_router
