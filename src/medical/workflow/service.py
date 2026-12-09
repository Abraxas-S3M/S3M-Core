"""MEDX workflow actions — authorization uses principal grants, never request-supplied role or tenant."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException

from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.insights import build_clinician_insights
from src.medical.patient360 import build_patient_360
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _patient_id_for_seed(seed: int) -> str:
    return generate_synthetic_bundle(seed).patient_id


def build_authorized_patient_360(*, principal: MedxWorkflowPrincipal, seed: int) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    patient_id = _patient_id_for_seed(seed)
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied for workflow principal")
    dashboard = build_patient_360(seed=seed)
    dashboard["ai_insights"] = build_clinician_insights(dashboard)
    dashboard["workflow"] = {
        "tenant_id": principal.tenant_id,
        "actor_id": principal.actor_id,
        "auth_source": principal.auth_source,
    }
    return dashboard


def workflow_status_payload(*, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
    return {
        "workflow_enabled": True,
        "inference_required": False,
        "principal": principal.to_public_dict(),
        "capabilities": {
            "read": principal.has_capability(MedxCapability.READ),
            "review": principal.has_capability(MedxCapability.REVIEW),
            "assignment": principal.has_capability(MedxCapability.ASSIGNMENT),
            "import": principal.has_capability(MedxCapability.IMPORT),
        },
    }


def review_queue_stub(*, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    return {
        "tenant_id": principal.tenant_id,
        "queue": [],
        "synthetic_only": True,
        "human_review_required": True,
    }


def import_gate_stub(*, principal: MedxWorkflowPrincipal, source_id: str) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    if not principal.allows_source(source_id):
        raise HTTPException(status_code=403, detail="Source grant denied for workflow principal")
    return {
        "source_id": source_id,
        "staged": True,
        "auto_execute": False,
        "tenant_id": principal.tenant_id,
    }