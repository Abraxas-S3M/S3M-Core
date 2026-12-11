"""RPM billing counters — reading days across month boundaries and 2026 code flags."""

from __future__ import annotations

from datetime import date

from src.medical.rpm.billing_log import summarize_patient_period
from src.medical.rpm.config import load_rpm_billing_rules
from src.medical.rpm.devices import AdapterKind
from src.medical.rpm.service import build_rpm_service


def test_billing_reading_days_across_month_boundary() -> None:
    rules = load_rpm_billing_rules()
    timestamps = []
    for day in range(1, 20):
        timestamps.append(f"2026-01-{day:02d}T12:00:00+00:00")
    for day in range(1, 6):
        timestamps.append(f"2026-02-{day:02d}T12:00:00+00:00")
    summaries = summarize_patient_period(
        patient_id="syn-rpm-bill",
        effective_timestamps=timestamps,
        management_minutes_by_month={"2026-01": 25, "2026-02": 12},
        as_of=date(2026, 2, 15),
        rules=rules,
    )
    jan = next(s for s in summaries if s.period_label == "2026-01")
    feb = next(s for s in summaries if s.period_label == "2026-02")
    assert jan.reading_days == 19
    assert feb.reading_days == 5
    assert jan.code_flags.get("99457") is True
    assert feb.code_flags.get("99470") is True


def test_billing_integrates_with_ingested_readings() -> None:
    svc = build_rpm_service()
    patient = "syn-rpm-ingest-bill"
    device = svc.register_device(
        patient_id=patient,
        manufacturer="Synthetic",
        model="Scale",
        serial_number="SN-WT",
    )
    samples = []
    for i in range(10):
        samples.append(
            {
                "type": "omh:body_weight",
                "value": 82.0 + i * 0.1,
                "startDate": f"2026-03-{i+1:02d}T09:00:00+00:00",
            }
        )
    svc.ingest_adapter_payload(
        patient_id=patient,
        device_id=device["id"],
        adapter_kind=AdapterKind.HEALTHKIT_EXPORT,
        payload={"samples": samples},
    )
    svc.record_management_time(
        patient_id=patient,
        minutes=15,
        actor_id="care-team-coordinator",
        recorded_at="2026-03-15T10:00:00+00:00",
    )
    summary = svc.billing_summary(patient_id=patient)
    mar = next(p for p in summary["periods"] if p["period_label"] == "2026-03")
    assert mar["reading_days"] == 10
    assert mar["management_minutes"] == 15
    assert mar["code_flags"].get("99445") is True
