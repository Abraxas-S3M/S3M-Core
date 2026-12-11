"""RPM programs — 30-day synthetic series, alert fatigue dedupe, follow-up routing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.medical.rpm.devices import AdapterKind
from src.medical.rpm.service import RpmService, build_rpm_service


def _day_series(base: float, *, days: int, tail_shift: float = 0.0, tail_days: int = 0) -> list[dict]:
    start = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
    samples = []
    for i in range(days):
        value = base + (tail_shift if i >= days - tail_days else 0)
        ts = (start + timedelta(days=i)).isoformat()
        samples.append(
            {
                "type": "healthkit:HKQuantityTypeIdentifierBloodPressureSystolic",
                "value": value,
                "startDate": ts,
            }
        )
    return samples


@pytest.fixture
def rpm() -> RpmService:
    return build_rpm_service()


def test_thirty_day_series_produces_drift_alerts(rpm) -> None:
    patient = "syn-rpm-bp-30d"
    device = rpm.register_device(
        patient_id=patient,
        manufacturer="Synthetic",
        model="BP cuff",
        serial_number="SN-30D",
    )
    device_id = device["id"]
    payload = {"samples": _day_series(128, days=24, tail_shift=14.0, tail_days=6)}
    out = rpm.ingest_adapter_payload(
        patient_id=patient,
        device_id=device_id,
        adapter_kind=AdapterKind.HEALTHKIT_EXPORT,
        payload=payload,
    )
    evals = out["evaluations"]
    bp_eval = next(e for e in evals if e["program_key"] == "blood_pressure_systolic")
    assert bp_eval["values_count"] == 24
    assert bp_eval["alerts"], "expected drift alerts on elevated tail"
    kinds = {a["kind"] for a in bp_eval["alerts"]}
    assert kinds & {"sustained_rise", "spike_high", "absolute_high"}


def test_dedupe_suppresses_repeated_alert_kind(rpm) -> None:
    patient = "syn-rpm-dedupe"
    device = rpm.register_device(
        patient_id=patient,
        manufacturer="Synthetic",
        model="BP cuff",
        serial_number="SN-DEDUPE",
    )
    device_id = device["id"]
    payload = {"samples": _day_series(125, days=20, tail_shift=12.0, tail_days=5)}
    first = rpm.ingest_adapter_payload(
        patient_id=patient,
        device_id=device_id,
        adapter_kind=AdapterKind.HEALTHKIT_EXPORT,
        payload=payload,
    )
    first_count = sum(len(e.get("alerts") or []) for e in first["evaluations"])
    second = rpm.ingest_adapter_payload(
        patient_id=patient,
        device_id=device_id,
        adapter_kind=AdapterKind.HEALTHKIT_EXPORT,
        payload=payload,
    )
    second_count = sum(len(e.get("alerts") or []) for e in second["evaluations"])
    assert first_count >= 1
    assert second_count == 0
    assert any(s.get("reason") == "dedupe" for e in second["evaluations"] for s in e.get("suppressed") or [])


def test_snooze_blocks_new_alerts(rpm) -> None:
    patient = "syn-rpm-snooze"
    coordinator = rpm._programs
    coordinator.snooze_alerts(
        patient_id=patient,
        program_key="blood_pressure_systolic",
        hours=4,
        reason="Patient on vacation — synthetic test",
        actor_id="care-team-coordinator",
    )
    result = coordinator.evaluate_patient_program(
        patient_id=patient,
        program_key="blood_pressure_systolic",
        owner_actor_id="care-team-coordinator",
    )
    assert result["alerts"] == []
    assert result["suppressed"][0]["reason"] == "snooze_active"
