"""Assemble multimodal review panel state for synthetic MEDX workflow."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from src.medical.imaging.access import unavailable_state, verify_imaging_entity_access
from src.medical.imaging.connector import get_ohif_connector
from src.medical.imaging.constants import (
    CHECKPOINT_DEMO_ID,
    DEMO_IMAGING_SOURCE,
    REPORT_REVISION_V1_ID,
    REVIEW_PIN_DEMO_ID,
    STUDY_CURRENT_LOCAL_ID,
    STUDY_PRIOR_LOCAL_ID,
    STUDY_WRONG_PATIENT_LOCAL_ID,
)
from src.medical.imaging.store import (
    ensure_imaging_schema,
    fetch_checkpoint,
    fetch_instance,
    fetch_report_revision,
    fetch_review_pin,
    fetch_study,
    list_annotations_for_instance,
    list_fhir_bindings,
    list_instances_for_study,
    list_observations_near_study,
    list_report_revisions_for_record,
    list_studies_for_patient,
    study_key_for,
)
from src.medical.workflow.db import get_medx_workflow_connection
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.seed_demo import CITED_TEXT, IMAGING_RECORD_ID
from src.medical.workflow.views import _require_patient_access, resolve_demo_patient_id


def _interpretation_change_explanation(
    *,
    revisions: List[Dict[str, Any]],
    study_versions_unchanged: bool,
) -> Optional[str]:
    if len(revisions) < 2:
        return None
    if not study_versions_unchanged:
        return None
    prev = revisions[-2].get("body_text") or ""
    curr = revisions[-1].get("body_text") or ""
    if prev == curr:
        return None
    return (
        "Imaging pixels and study version are unchanged; the radiology interpretation "
        "(report text) was amended. Review the amended passage against the prior read."
    )


def multimodal_review_panel(
    *,
    principal: MedxWorkflowPrincipal,
    selected_study_key: Optional[str] = None,
    report_revision_id: Optional[str] = None,
    checkpoint_id: Optional[str] = None,
) -> Dict[str, Any]:
    ensure_imaging_schema()
    patient_id = resolve_demo_patient_id()
    _require_patient_access(principal, patient_id)
    conn = get_medx_workflow_connection()

    cp_id = checkpoint_id or CHECKPOINT_DEMO_ID
    checkpoint = fetch_checkpoint(conn, cp_id)
    if checkpoint is None:
        raise HTTPException(status_code=404, detail="Evidence checkpoint not found")

    studies = list_studies_for_patient(conn, patient_id)
    study_key = selected_study_key or str(checkpoint["study_key"])
    study = fetch_study(conn, study_key)
    if study is None:
        raise HTTPException(status_code=404, detail="Study not found")

    study_access = verify_imaging_entity_access(
        principal=principal,
        bound_patient_id=str(study["patient_id"]),
        patient_binding_verified=bool(study["patient_binding_verified"]),
        source_system=str(study["source_system"]),
    )

    revisions = list_report_revisions_for_record(conn, IMAGING_RECORD_ID)
    active_revision_id = report_revision_id or (revisions[-1]["revision_id"] if revisions else REPORT_REVISION_V1_ID)
    active_revision = fetch_report_revision(conn, active_revision_id)
    if active_revision is None:
        raise HTTPException(status_code=404, detail="Report revision not found")

    study_versions_unchanged = all(int(s.get("version") or 1) == 1 for s in studies if s["patient_id"] == patient_id)
    amendment_explanation = _interpretation_change_explanation(
        revisions=revisions,
        study_versions_unchanged=study_versions_unchanged,
    )

    cited_start = int(checkpoint["span_start"])
    cited_end = int(checkpoint["span_end"])
    body_for_passage = str(active_revision["body_text"])
    cited_passage = body_for_passage[cited_start:cited_end] if cited_end <= len(body_for_passage) else CITED_TEXT

    instances: List[Dict[str, Any]] = []
    for inst_row in list_instances_for_study(conn, study_key):
        inst_access = verify_imaging_entity_access(
            principal=principal,
            bound_patient_id=str(study["patient_id"]),
            patient_binding_verified=bool(study["patient_binding_verified"]),
            source_system=str(inst_row["source_system"]),
        )
        payload = dict(inst_row)
        payload["access"] = inst_access.to_dict()
        if not inst_access.allowed or not inst_row.get("media_available"):
            payload["viewer_state"] = unavailable_state(
                entity_kind="instance",
                entity_key=str(inst_row["instance_key"]),
                decision=inst_access if not inst_access.allowed else None,
                missing_media=not bool(inst_row.get("media_available")),
                viewer_disabled=True,
            )
        else:
            payload["viewer_state"] = {
                "available": True,
                "local_fixture_only": True,
                "media_url": f"/api/medx/workflow/demo/imaging/media/{inst_row['instance_key']}",
                "thumbnail_url": (
                    f"/api/medx/workflow/demo/imaging/thumbnail/{inst_row['instance_key']}"
                    if inst_row.get("thumbnail_relative_path")
                    else None
                ),
            }
        payload["annotations"] = list_annotations_for_instance(conn, str(inst_row["instance_key"]))
        instances.append(payload)

    pin = fetch_review_pin(conn, REVIEW_PIN_DEMO_ID)
    nearby = list_observations_near_study(
        conn, patient_id=patient_id, study_acquisition_time=str(study["acquisition_time"])
    )

    ohif_ref = get_ohif_connector().build_authorized_study_reference(
        principal=principal,
        study_key=study_key,
        patient_id=str(study["patient_id"]),
        source_system=str(study["source_system"]),
        patient_binding_verified=bool(study["patient_binding_verified"]),
    )

    wrong_study_key = study_key_for(DEMO_IMAGING_SOURCE, STUDY_WRONG_PATIENT_LOCAL_ID)
    wrong_study = fetch_study(conn, wrong_study_key)

    prior_key = study_key_for(DEMO_IMAGING_SOURCE, STUDY_PRIOR_LOCAL_ID)
    current_key = study_key_for(DEMO_IMAGING_SOURCE, STUDY_CURRENT_LOCAL_ID)

    def _instances_payload(target_study_key: str) -> List[Dict[str, Any]]:
        st = fetch_study(conn, target_study_key)
        if st is None:
            return []
        out: List[Dict[str, Any]] = []
        for inst_row in list_instances_for_study(conn, target_study_key):
            inst_access = verify_imaging_entity_access(
                principal=principal,
                bound_patient_id=str(st["patient_id"]),
                patient_binding_verified=bool(st["patient_binding_verified"]),
                source_system=str(inst_row["source_system"]),
            )
            payload = dict(inst_row)
            payload["access"] = inst_access.to_dict()
            if not inst_access.allowed or not inst_row.get("media_available"):
                payload["viewer_state"] = unavailable_state(
                    entity_kind="instance",
                    entity_key=str(inst_row["instance_key"]),
                    decision=inst_access if not inst_access.allowed else None,
                    missing_media=not bool(inst_row.get("media_available")),
                    viewer_disabled=True,
                )
            else:
                payload["viewer_state"] = {
                    "available": True,
                    "local_fixture_only": True,
                    "media_url": f"/api/medx/workflow/demo/imaging/media/{inst_row['instance_key']}",
                    "thumbnail_url": (
                        f"/api/medx/workflow/demo/imaging/thumbnail/{inst_row['instance_key']}"
                        if inst_row.get("thumbnail_relative_path")
                        else None
                    ),
                }
            payload["annotations"] = list_annotations_for_instance(conn, str(inst_row["instance_key"]))
            out.append(payload)
        return out

    comparison_instances = {
        "prior": _instances_payload(prior_key),
        "current": _instances_payload(current_key),
    }

    return {
        "synthetic": True,
        "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
        "inference_enabled": False,
        "external_viewer_connection": False,
        "patient_id": patient_id,
        "selected_study": {
            **study,
            "access": study_access.to_dict(),
            "fhir_bindings": list_fhir_bindings(conn, study_key),
            "unavailable": (
                unavailable_state(
                    entity_kind="study",
                    entity_key=study_key,
                    decision=study_access,
                    viewer_disabled=True,
                )
                if not study_access.allowed
                else None
            ),
        },
        "studies": [
            {
                **s,
                "fhir_bindings": list_fhir_bindings(conn, str(s["study_key"])),
                "label_display": s.get("label") or s["local_id"],
            }
            for s in studies
        ],
        "instances": instances,
        "comparison_instances": comparison_instances,
        "report": {
            "record_id": IMAGING_RECORD_ID,
            "active_revision_id": active_revision_id,
            "revisions": revisions,
            "cited_passage": cited_passage,
            "cited_text_canonical": str(checkpoint["cited_text"]),
            "amendment_explanation": amendment_explanation,
            "fhir_bindings": list_fhir_bindings(conn, active_revision_id),
        },
        "evidence_checkpoint": checkpoint,
        "review_version_pin": pin,
        "nearby_observations": nearby,
        "specialist_interpretations": [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM medx_imaging_interpretation WHERE study_key IN (SELECT study_key FROM medx_imaging_study WHERE patient_id = ?)",
                (patient_id,),
            ).fetchall()
        ],
        "viewer_connector_reference": ohif_ref.to_dict(),
        "diagnostics": {
            "wrong_patient_study_key": wrong_study_key,
            "wrong_patient_binding_verified": bool(wrong_study["patient_binding_verified"]) if wrong_study else False,
            "prior_study_key": study_key_for(DEMO_IMAGING_SOURCE, STUDY_PRIOR_LOCAL_ID),
        },
        "principal": principal.to_public_dict(),
    }


def access_probe_study(
    *,
    principal: MedxWorkflowPrincipal,
    study_key: str,
) -> Dict[str, Any]:
    ensure_imaging_schema()
    conn = get_medx_workflow_connection()
    study = fetch_study(conn, study_key)
    if study is None:
        raise HTTPException(status_code=404, detail="Study not found")
    decision = verify_imaging_entity_access(
        principal=principal,
        bound_patient_id=str(study["patient_id"]),
        patient_binding_verified=bool(study["patient_binding_verified"]),
        source_system=str(study["source_system"]),
    )
    if not principal.allows_patient(str(study["patient_id"])):
        _require_patient_access(principal, str(study["patient_id"]))
    return {"study_key": study_key, "access": decision.to_dict(), "study": study}