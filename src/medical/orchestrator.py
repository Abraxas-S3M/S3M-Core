"""MEDX orchestrator — synthetic Patient 360 and registry views; no weight execution."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional

from src.medical.acquisition.preflight import run_acquisition_preflight
from src.medical.adapters.registry import adapter_status_map
from src.medical.clinical_safety import assert_role_allowed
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
        }

    def preflight(self, *, skip_r2: bool = False) -> Dict[str, Any]:
        return run_acquisition_preflight(registry=self._registry, skip_r2=skip_r2).to_dict()

    def patient_360(self, *, seed: int = 42, role: str = "medx_demo") -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        dashboard = build_patient_360(seed=seed)
        dashboard["ai_insights"] = build_clinician_insights(dashboard)
        return dashboard


@lru_cache(maxsize=1)
def get_medx_orchestrator() -> MedxOrchestrator:
    return MedxOrchestrator()