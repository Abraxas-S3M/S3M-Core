from datetime import datetime, timedelta, timezone

from src.medical.disclosure_accounting.models import DisclosureKind, RecordDisclosureRequest
from src.medical.disclosure_accounting.service import DisclosureAccountingService
from src.medical.disclosure_accounting.store import DisclosureStore


def test_six_year_disclosure_report(tmp_path) -> None:
    store = DisclosureStore(db_path=str(tmp_path / "disc.db"))
    svc = DisclosureAccountingService(store=store)
    old = (datetime.now(timezone.utc) - timedelta(days=365 * 2)).isoformat()
    svc.record(
        RecordDisclosureRequest(
            patient_ref="synthetic-patient-demo",
            kind=DisclosureKind.FHIR_WRITEBACK,
            recipient="synthetic-hospital-fhir",
            purpose="care_coordination",
            data_classes=["medications"],
            disclosed_at=old,
        )
    )
    svc.record(
        RecordDisclosureRequest(
            patient_ref="synthetic-patient-demo",
            kind=DisclosureKind.EXPORT,
            recipient="synthetic-research-lab",
            purpose="research",
            data_classes=["labs"],
        )
    )
    report = svc.patient_report(tenant_id="synthetic-tenant", patient_ref="synthetic-patient-demo")
    assert report.window_years == 6
    assert len(report.disclosures) == 2
    assert report.draft_notice.startswith("DRAFT")
