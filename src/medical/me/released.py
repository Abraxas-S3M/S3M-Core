"""Released-only patient aggregates — drafts and unreleased clinician content excluded."""

from __future__ import annotations

from typing import List, Optional

from src.medical.me.constants import ME_RELEASE_KINDS
from src.medical.me.models import MeExcludedSource, MeReleasedItem
from src.medical.me.store import PatientMeStore


# Sources intentionally withheld from patient /me/released until clinician release (MX-54).
_DEFAULT_EXCLUDED: tuple[tuple[str, str], ...] = (
    ("workflow_finding_draft", "Clinician imaging workflow drafts are not patient-released."),
    ("precision_unapproved", "Precision summaries require explicit clinician patient release."),
    ("med_rec_unreconciled", "Medication reconciliation drafts are not patient decisions."),
    ("ambient_visit_note", "Ambient SOAP drafts remain clinician-owned until sign-off."),
)


def build_released_response(
    store: PatientMeStore,
    *,
    tenant_id: str,
    patient_id: str,
    kind: Optional[str] = None,
) -> tuple[List[MeReleasedItem], List[MeExcludedSource]]:
    if kind and kind not in ME_RELEASE_KINDS:
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail="invalid_released_kind")
    rows = store.list_released(tenant_id=tenant_id, patient_id=patient_id, kind=kind)
    items = [
        MeReleasedItem(
            item_id=str(r["item_id"]),
            kind=str(r["kind"]),
            title=str(r["title"]),
            released_at=str(r["released_at"]),
            locale=str(r.get("locale") or "en"),
            summary=str(r.get("summary") or ""),
        )
        for r in rows
    ]
    excluded = [MeExcludedSource(source=s, reason=reason) for s, reason in _DEFAULT_EXCLUDED]
    return items, excluded
