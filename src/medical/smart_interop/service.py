"""SMART + CDS façade for MEDX interoperability module."""

from __future__ import annotations

from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.smart_interop.cds_service import CdsHooksService, get_cds_hooks_service
from src.medical.smart_interop.models import SmartInteropHealthResponse
from src.medical.smart_interop.smart_launch import SmartLaunchService, get_smart_launch_service
from src.medical.smart_interop.store import SmartInteropStore


class SmartInteropService:
    def __init__(self) -> None:
        self._store = SmartInteropStore()
        self._launch = get_smart_launch_service()
        self._cds = get_cds_hooks_service()

    @property
    def launch(self) -> SmartLaunchService:
        return self._launch

    @property
    def cds(self) -> CdsHooksService:
        return self._cds

    @require_consent(category="care_coordination", purpose="smart_interop_health")
    def health(self, *, principal, patient_ref: str = "synthetic") -> SmartInteropHealthResponse:
        append_audit("smart_interop", "health_check", {"patient_ref": patient_ref})
        banner = t("health.banner", locale="en", domain="smart_interop") or "DRAFT — clinician review required"
        return SmartInteropHealthResponse(draft_notice=banner)


def get_smart_interop_service() -> SmartInteropService:
    return SmartInteropService()
