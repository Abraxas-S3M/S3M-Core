"""MEDX orchestrator — synthetic Patient 360 and registry views; no weight execution."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional

from src.medical.acquisition.preflight import run_acquisition_preflight
from src.medical.adapters.registry import adapter_status_map
from src.medical.admission import admission_summary
from src.medical.audit import audit_report
from src.medical.clinical_safety import assert_role_allowed
from src.medical.fhir.backend import fhir_backend_summary
from src.medical.fhir.intake import import_fhir_bundle_envelope
from src.medical.fhir.store import get_intake_store, reset_default_intake_store
from src.medical.integrations.catalog import integration_snapshot
from src.medical.flags import medx_api_enabled, medx_inference_enabled
from src.medical.insights import build_clinician_insights
from src.medical.patient360 import build_patient_360
from src.medical.registry import MedxModelRegistry


class MedxOrchestrator:
    """Healthcare domain coordinator isolated from military quad-engine routing."""

    CLINICAL_ROLES = ("clinician", "researcher", "auditor", "medx_demo")

    def __init__(self, registry: Optional[MedxModelRegistry] = None) -> None:
        self._registry = registry or MedxModelRegistry.from_config()

    def status(self) -> Dict[str, Any]:
        return {
            "domain": "medx",
            "api_enabled": medx_api_enabled(),
            "inference_enabled": medx_inference_enabled(),
            "human_review_required": True,
            "autonomous_treatment_enabled": False,
            "registry": self._registry.summary(),
            "adapters": adapter_status_map(),
            "fhir_backend": fhir_backend_summary(),
        }

    def upstream_audits(self) -> Dict[str, Any]:
        return audit_report()

    def integrations(self, *, patient_id: str = "synthetic-demo") -> Dict[str, Any]:
        return integration_snapshot(patient_id=patient_id)

    def model_admission(self) -> Dict[str, Any]:
        return admission_summary(registry=self._registry)

    def preflight(self, *, skip_r2: bool = False) -> Dict[str, Any]:
        return run_acquisition_preflight(registry=self._registry, skip_r2=skip_r2).to_dict()

    def patient_360(self, *, seed: int = 42, role: str = "medx_demo") -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        dashboard = build_patient_360(seed=seed)
        dashboard["ai_insights"] = build_clinician_insights(dashboard)
        return dashboard

    def import_fhir_bundle(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """Import a checked-in or adapter-supplied FHIR collection Bundle envelope."""
        result = import_fhir_bundle_envelope(envelope, store=get_intake_store())
        return result.to_dict()

    def reset_fhir_intake_store(self) -> Dict[str, Any]:
        """Reset in-memory intake database for deterministic demonstrations."""
        reset_default_intake_store()
        return {"reset": True}


@lru_cache(maxsize=1)
def get_medx_orchestrator() -> MedxOrchestrator:
    return MedxOrchestrator()