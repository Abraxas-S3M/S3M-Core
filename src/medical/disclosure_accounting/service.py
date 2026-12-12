"""Record disclosures and produce HIPAA accounting reports."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Optional
from uuid import uuid4

from src.medical.disclosure_accounting.models import (
    DisclosureRecord,
    DisclosureReport,
    RecordDisclosureRequest,
)
from src.medical.disclosure_accounting.store import DisclosureStore, six_year_window_start
from src.medical.platform_hooks import append_audit
from src.medical.security_events.pseudonym import patient_pseudonym


class DisclosureAccountingService:
    def __init__(self, store: Optional[DisclosureStore] = None) -> None:
        self._store = store or DisclosureStore()

    def record(self, request: RecordDisclosureRequest) -> DisclosureRecord:
        disclosed_at = request.disclosed_at or datetime.now(timezone.utc).isoformat()
        record = DisclosureRecord(
            disclosure_id=f"disc-{uuid4().hex[:12]}",
            patient_ref=request.patient_ref,
            tenant_id=request.tenant_id,
            kind=request.kind,
            recipient=request.recipient,
            purpose=request.purpose,
            data_classes=list(request.data_classes),
            disclosed_at=disclosed_at,
            metadata=dict(request.metadata),
        )
        self._store.append(record)
        append_audit(
            "disclosures",
            "disclosure_recorded",
            {
                "disclosure_id": record.disclosure_id,
                "kind": record.kind.value,
                "patient_pseudonym": patient_pseudonym(record.tenant_id, record.patient_ref),
                "recipient": record.recipient,
            },
        )
        return record

    def patient_report(
        self,
        *,
        tenant_id: str,
        patient_ref: str,
        window_years: int = 6,
    ) -> DisclosureReport:
        now = datetime.now(timezone.utc)
        since = now.replace(year=now.year - window_years) if window_years else six_year_window_start(now)
        if window_years == 6:
            since = six_year_window_start(now)
        disclosures = self._store.list_for_patient(
            tenant_id=tenant_id,
            patient_ref=patient_ref,
            since=since,
        )
        return DisclosureReport(
            patient_ref=patient_ref,
            tenant_id=tenant_id,
            window_years=window_years,
            disclosures=disclosures,
        )


@lru_cache(maxsize=1)
def get_disclosure_accounting_service() -> DisclosureAccountingService:
    return DisclosureAccountingService()
