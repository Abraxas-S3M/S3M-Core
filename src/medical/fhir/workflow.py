"""MEDX demo workflow — evidence, findings, change briefs, follow-up obligations."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Mapping, Optional

from src.medical.fhir.store import MedxIntakeStore

# Prompt 06 demonstration identifiers (stable across imports).
DEMO06_PATIENT_BINDING = "patient-demo-06"
DEMO06_FINDING_ID = "FIND-DEMO06-PULM-NODULE"
DEMO06_OBLIGATION_ID = "OBL-DEMO06-CT-FOLLOWUP"

_NODULE_RE = re.compile(r"\bnodule\b", re.IGNORECASE)


def route_import_workflow(
    store: MedxIntakeStore,
    *,
    patient_binding_id: str,
    intake_key: str,
    diagnostic_report: Mapping[str, Any],
    report_projection: Mapping[str, Any],
    predecessor_revision_key: Optional[str],
) -> Dict[str, Any]:
    """Deterministic workflow side effects for synthetic radiology amendment demos."""
    if patient_binding_id != DEMO06_PATIENT_BINDING:
        return {"routed": False, "reason": "patient_not_in_demo_workflow"}

    locator = report_projection.get("evidence_locator") or {}
    conclusion = report_projection.get("conclusion")
    conclusion_text = conclusion if isinstance(conclusion, str) else ""
    has_nodule = bool(_NODULE_RE.search(conclusion_text))

    evidence_id = _stable_id("EV", intake_key, "rad-conclusion")
    store.add_evidence(
        evidence_id=evidence_id,
        patient_binding_id=patient_binding_id,
        intake_key=intake_key,
        locator=locator,
        excerpt=conclusion_text[:500],
        detail={
            "resource_type": "DiagnosticReport",
            "upstream_id": diagnostic_report.get("id"),
            "meta_version_id": (diagnostic_report.get("meta") or {}).get("versionId"),
            "predecessor_revision_key": predecessor_revision_key,
        },
    )

    if has_nodule:
        finding_status = "affected"
        finding_title = "Incidental pulmonary nodule noted on amended synthetic chest radiograph"
        obligation_status = "reopened"
        obligation_title = "CT chest follow-up per incidental nodule protocol (synthetic obligation)"
        brief_summary = "Amended DiagnosticReport.conclusion introduces nodule language; reopen follow-up."
    else:
        finding_status = "stable"
        finding_title = "No pulmonary nodule language in synthetic chest radiograph conclusion"
        obligation_status = "satisfied"
        obligation_title = "No CT follow-up required for current synthetic conclusion"
        brief_summary = "Original DiagnosticReport.conclusion without nodule; obligation remains satisfied."

    store.upsert_finding(
        finding_id=DEMO06_FINDING_ID,
        patient_binding_id=patient_binding_id,
        status=finding_status,
        title=finding_title,
        evidence_locator=locator,
        intake_key=intake_key,
    )
    store.upsert_obligation(
        obligation_id=DEMO06_OBLIGATION_ID,
        patient_binding_id=patient_binding_id,
        status=obligation_status,
        title=obligation_title,
        intake_key=intake_key,
    )

    brief_id = _stable_id("CB", intake_key, "brief")
    store.add_change_brief(
        brief_id=brief_id,
        patient_binding_id=patient_binding_id,
        intake_key=intake_key,
        summary=brief_summary,
        detail={
            "finding_id": DEMO06_FINDING_ID,
            "finding_status": finding_status,
            "obligation_id": DEMO06_OBLIGATION_ID,
            "obligation_status": obligation_status,
            "evidence_id": evidence_id,
            "amendment_detected": has_nodule and predecessor_revision_key is not None,
        },
    )

    return {
        "routed": True,
        "finding_id": DEMO06_FINDING_ID,
        "finding_status": finding_status,
        "obligation_id": DEMO06_OBLIGATION_ID,
        "obligation_status": obligation_status,
        "evidence_id": evidence_id,
        "change_brief_id": brief_id,
    }


def build_follow_up_questions(patient_binding_id: str, obligation_status: str) -> list[str]:
    """Clinician-facing follow-up prompts tied to obligation state."""
    if patient_binding_id != DEMO06_PATIENT_BINDING:
        return []
    if obligation_status == "reopened":
        return [
            "Has CT chest been scheduled for the incidental nodule (synthetic workflow)?",
            "Was the amended radiology conclusion attested by a qualified interpreter?",
        ]
    return ["Document reason incidental nodule follow-up is not required for this synthetic chart."]


def _stable_id(prefix: str, intake_key: str, suffix: str) -> str:
    digest = hashlib.sha256(f"{intake_key}:{suffix}".encode()).hexdigest()[:12]
    return f"{prefix}-{digest}"