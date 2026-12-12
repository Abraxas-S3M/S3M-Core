"""CDS Hooks orchestration — discovery, hook handlers, feedback audit."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Mapping, Optional

from src.medical.follow_up.service import build_follow_up_service
from src.medical.platform_hooks import append_audit
from src.medical.precision.interaction_service import get_interaction_screening_service
from src.medical.rpm.store import get_rpm_store
from src.medical.smart_interop.cds_cards import (
    build_medication_cards,
    build_patient_view_summary_card,
    extract_medication_codes,
)
from src.medical.smart_interop.config import load_smart_interop_config
from src.medical.smart_interop.pgx_port import get_pgx_phenotype_provider
from src.medical.regulatory.basis import basis_for_cds_hook
from src.medical.smart_interop.cds_models import CdsHookCardsResponse
from src.medical.smart_interop.store import SmartInteropStore


class CdsHooksService:
    def __init__(self, store: Optional[SmartInteropStore] = None) -> None:
        self._store = store or SmartInteropStore()
        self._cfg = load_smart_interop_config()

    def discovery_document(self) -> Dict[str, Any]:
        prefetch = {
            "patient": "Patient/{{context.patientId}}",
            "medications": "MedicationRequest?patient={{context.patientId}}",
        }
        services = [
            {
                "id": "patient-view",
                "hook": "patient-view",
                "title": "MEDX follow-up & RPM summary",
                "description": "DRAFT — open follow-up obligations and RPM exception snapshot.",
                "prefetch": {"patient": prefetch["patient"]},
            },
            {
                "id": "order-select",
                "hook": "order-select",
                "title": "MEDX medication interaction + PGx (draft)",
                "description": "DRAFT — R2 interaction and PGx findings with Precision app links.",
                "prefetch": prefetch,
            },
            {
                "id": "order-sign",
                "hook": "order-sign",
                "title": "MEDX medication interaction + PGx at sign (draft)",
                "description": "DRAFT — same screening as order-select; clinician must accept suggestions manually.",
                "prefetch": prefetch,
            },
        ]
        return {"services": services}

    def _patient_id_from_context(self, body: Mapping[str, Any]) -> str:
        ctx = body.get("context") or {}
        pid = ctx.get("patientId") or ctx.get("patient")
        if not pid and isinstance(body.get("prefetch"), dict):
            patient = body["prefetch"].get("patient")
            if isinstance(patient, dict):
                pid = patient.get("id")
        return str(pid or "Patient/synthetic-smart-01")

    def patient_view(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        patient_id = self._patient_id_from_context(body)
        follow = build_follow_up_service()
        inbox = follow.list_inbox(
            viewer_id="cds-hooks-synthetic",
            role="physician",
            patient_id=patient_id.replace("Patient/", "") if patient_id.startswith("Patient/") else patient_id,
        )
        open_items = [i for i in inbox.get("items", []) if i.get("status") in ("open", "pending_transfer")]
        rpm = get_rpm_store()
        bare = patient_id.split("/")[-1]
        alerts = rpm.list_alerts(patient_id=bare, limit=20)
        card = build_patient_view_summary_card(open_obligations=open_items, rpm_alerts=alerts)
        append_audit(
            "smart_interop",
            "cds_patient_view",
            {"patient_ref": bare, "obligation_count": len(open_items), "rpm_alert_count": len(alerts)},
        )
        payload = CdsHookCardsResponse(
            cards=[card],
            basis=basis_for_cds_hook(hook="patient-view", card_count=1),
        )
        return payload.model_dump()

    def medication_hook(self, body: Mapping[str, Any], *, hook: str) -> Dict[str, Any]:
        context = body.get("context") or {}
        patient_id = self._patient_id_from_context(body)
        med_names = extract_medication_codes(context)
        if not med_names:
            med_names = ["simvastatin"]
        pgx = get_pgx_phenotype_provider()
        phenotypes = pgx.phenotypes_for_patient(patient_id)
        screen_svc = get_interaction_screening_service()
        report = screen_svc.screen(med_names, phenotypes, audit_patient_ref=patient_id)
        smart_cfg = self._cfg.get("smart", {})
        precision_url = str(smart_cfg.get("precision_smart_app_url") or "/")
        cards = build_medication_cards(report.findings, precision_app_url=precision_url)
        if not cards:
            cards = [
                {
                    "uuid": "medx-no-findings",
                    "summary": "DRAFT — clinician review required: no interaction findings for synthetic order",
                    "indicator": "info",
                    "source": {"label": "Abraxas MEDX", "url": precision_url},
                }
            ]
        append_audit(
            "smart_interop",
            f"cds_{hook}",
            {
                "patient_ref": patient_id,
                "medications": med_names,
                "finding_count": len(report.findings),
                "max_severity": report.max_severity,
            },
        )
        payload = CdsHookCardsResponse(
            cards=cards,
            basis=basis_for_cds_hook(hook=hook, card_count=len(cards)),
        )
        return payload.model_dump()

    def record_feedback(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        hook = str(body.get("hook") or "unknown")
        card_id = body.get("card") or body.get("cardId")
        outcome = str(body.get("outcome") or body.get("accept") or "logged")
        fb_id = self._store.record_cds_feedback(
            hook=hook,
            card_id=str(card_id) if card_id else None,
            outcome=outcome,
            payload=dict(body),
        )
        append_audit("smart_interop", "cds_feedback", {"feedback_id": fb_id, "hook": hook, "outcome": outcome})
        return {"feedback_id": fb_id, "status": "logged"}


@lru_cache(maxsize=1)
def get_cds_hooks_service() -> CdsHooksService:
    return CdsHooksService()
