"""Engineering-only HTTP surface for silent pilot evaluation reports."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends

from src.medical.silent_pilot.constants import SYNTHETIC_ENGINEERING_LABEL
from src.medical.silent_pilot.runner import SilentPilotRunner, summarize_report
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

silent_pilot_router = APIRouter(prefix="/pilot/silent-eval", tags=["MEDX Silent Pilot Engineering"])


@silent_pilot_router.post("/run")
async def silent_pilot_run(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Run synthetic adjudication + shadow comparison; never writes to live task surfaces."""
    del principal
    from pathlib import Path

    report = SilentPilotRunner().build_report(repo_root=Path.cwd())
    report["summary_text"] = summarize_report(report)
    report["deployment_note"] = (
        f"Label {SYNTHETIC_ENGINEERING_LABEL}: not for clinician, patient, or operational task UI."
    )
    return report


@silent_pilot_router.get("/protocol-agenda")
async def silent_pilot_agenda(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    from src.medical.silent_pilot.protocol import load_protocol

    protocol = load_protocol()
    return {
        "synthetic_label": SYNTHETIC_ENGINEERING_LABEL,
        "protocol_id": protocol.get("protocol_id"),
        "protocol_version": protocol.get("protocol_version"),
        "agenda_awaiting_hospital_owner": protocol.get("agenda_awaiting_hospital_owner"),
        "acceptance_thresholds": protocol.get("acceptance_thresholds"),
    }
# MX-03 convention export
router = silent_pilot_router
