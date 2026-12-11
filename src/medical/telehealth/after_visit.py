"""After-visit summary drafts — bilingual, clinician sign-off before patient release."""

from __future__ import annotations

from typing import Optional

from src.medical.platform_hooks import append_audit, t
from src.medical.telehealth.models import AfterVisitSummaryDraft, VisitRecord, utc_now_iso
from src.medical.telehealth.store import TelehealthStore

_DRAFT_LABEL = "DRAFT — clinician review required"


class AfterVisitService:
    def __init__(self, store: TelehealthStore) -> None:
        self._store = store

    def draft_summary(self, visit: VisitRecord, *, locale: str = "en") -> AfterVisitSummaryDraft:
        heading = t("avs.heading", locale)
        body = t("avs.body_template", locale).format(
            visit_id=visit.visit_id,
            visit_type=visit.visit_type.value,
        )
        avs = AfterVisitSummaryDraft(
            visit_id=visit.visit_id,
            locale=locale,
            label=_DRAFT_LABEL,
            summary=f"{heading}\n{body}",
        )
        self._store.save_avs(avs)
        append_audit("telehealth", "avs_drafted", {"visit_id": visit.visit_id, "locale": locale})
        return avs

    def clinician_sign_off(self, visit_id: str, *, locale: str, clinician_id: str) -> AfterVisitSummaryDraft:
        avs = self._store.get_avs(visit_id, locale)
        if avs is None:
            raise ValueError("avs_not_found")
        avs.clinician_signed_off = True
        avs.signed_off_by = clinician_id
        avs.signed_off_at = utc_now_iso()
        self._store.save_avs(avs)
        append_audit(
            "telehealth",
            "avs_signed_off",
            {"visit_id": visit_id, "clinician_id": clinician_id, "locale": locale},
        )
        return avs

    def release_to_patient(self, visit_id: str, *, locale: str) -> AfterVisitSummaryDraft:
        avs = self._store.get_avs(visit_id, locale)
        if avs is None:
            raise ValueError("avs_not_found")
        if not avs.clinician_signed_off:
            raise ValueError("sign_off_required")
        avs.released_at = utc_now_iso()
        self._store.save_avs(avs)
        append_audit("telehealth", "avs_released", {"visit_id": visit_id, "locale": locale})
        return avs

    def get(self, visit_id: str, locale: str) -> Optional[AfterVisitSummaryDraft]:
        return self._store.get_avs(visit_id, locale)
