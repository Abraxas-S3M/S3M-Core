"""Imaging interoperability orchestration — DICOMweb search, OHIF hand-off, MONAI sandbox enqueue."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.medical.imaging.access import verify_imaging_entity_access
from src.medical.imaging.dicomweb import (
    DicomWebClient,
    QidoQueryParams,
    load_dicomweb_config,
    recorded_qido_http_fetcher,
)
from src.medical.imaging.monai_sandbox import (
    MonaiSandboxJobRequest,
    MonaiSandboxJobResult,
    submit_monai_sandbox_job,
)
from src.medical.imaging.ohif_handoff import build_authorized_ohif_handoff, load_ohif_handoff_config
from src.medical.platform_hooks import append_audit, t
from src.medical.workflow.principal import MedxWorkflowPrincipal

_DRAFT = "DRAFT — clinician review required"


class ImagingInteropService:
    def search_studies(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        source_system: str,
        study_instance_uid: Optional[str] = None,
        use_recorded_fixture: bool = True,
    ) -> Dict[str, Any]:
        access = verify_imaging_entity_access(
            principal=principal,
            bound_patient_id=patient_id,
            patient_binding_verified=True,
            source_system=source_system,
        )
        if not access.allowed:
            return {"allowed": False, "access": access.to_dict(), "studies": []}

        cfg = load_dicomweb_config()
        fetcher = recorded_qido_http_fetcher() if use_recorded_fixture else None
        client = DicomWebClient(config=cfg, http_fetch=fetcher)
        params = QidoQueryParams(patient_id=patient_id, study_instance_uid=study_instance_uid)
        # Recorded transport works with enabled=false; live path requires operator enablement.
        studies = client.qido_search_studies(params)
        payload = {
            "allowed": True,
            "access": access.to_dict(),
            "studies": [s.to_fhir_imaging_study_dict() for s in studies],
            "draft_notice": t("imaging.interop.search.banner", locale="en") or _DRAFT,
            "mode": "recorded_fixture" if use_recorded_fixture else "live_dicomweb",
        }
        append_audit(
            "imaging",
            "dicomweb_qido_search",
            {"patient_id": patient_id, "study_count": len(studies), "source_system": source_system},
        )
        return payload

    def ohif_handoff(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        source_system: str,
        study_instance_uid: str,
    ) -> Dict[str, Any]:
        access = verify_imaging_entity_access(
            principal=principal,
            bound_patient_id=patient_id,
            patient_binding_verified=True,
            source_system=source_system,
        )
        if not access.allowed:
            return {"allowed": False, "access": access.to_dict()}

        handoff = build_authorized_ohif_handoff(
            study_instance_uid=study_instance_uid,
            actor_id=principal.actor_id,
            config=load_ohif_handoff_config(),
        )
        handoff["allowed"] = True
        handoff["access"] = access.to_dict()
        handoff["banner"] = t("imaging.interop.viewer.banner", locale="en") or _DRAFT
        append_audit(
            "imaging",
            "ohif_viewer_handoff",
            {"study_instance_uid": study_instance_uid, "actor_id": principal.actor_id},
        )
        return handoff

    def enqueue_monai_job(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        request: MonaiSandboxJobRequest,
        admission_check: Optional[Any] = None,
    ) -> MonaiSandboxJobResult:
        _ = principal  # future: capability gate per radiology research role
        result = submit_monai_sandbox_job(request, admission_check=admission_check)
        from src.medical.imaging.monai_sandbox import sandbox_job_audit_payload

        append_audit("imaging", "monai_sandbox_job_queued", sandbox_job_audit_payload(result))
        return result
