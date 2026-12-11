"""RPM program enrolment, drift evaluation, alert fatigue, and care-team queue routing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence

from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.rpm.config import RpmProgramSpec, RpmThresholdsDocument, get_rpm_thresholds
from src.medical.rpm.personal_baseline_drift import detect
from src.medical.rpm.store import RpmStore


def _parse_iso(ts: str) -> datetime:
    normalized = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class RpmProgramCoordinator:
    """Enrols patients, runs R5 drift per program, and routes explainable alerts to follow-up inbox."""

    def __init__(
        self,
        *,
        store: RpmStore,
        thresholds: Optional[RpmThresholdsDocument] = None,
        follow_up_router: Optional[FollowUpWorkflowRouter] = None,
        now_fn: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self._store = store
        self._thresholds = thresholds or get_rpm_thresholds()
        self._follow_up = follow_up_router
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def enroll(
        self,
        *,
        patient_id: str,
        program_key: str,
        owner_actor_id: str,
    ) -> Dict[str, Any]:
        spec = self._thresholds.programs.get(program_key)
        if spec is None:
            raise ValueError("unknown_program")
        enrollment_id = self._store.upsert_enrollment(
            patient_id=patient_id,
            program_key=program_key,
            program_id=spec.program_id,
            owner_actor_id=owner_actor_id,
        )
        self._store.append_audit(
            domain="rpm",
            event_type="enrollment",
            payload={"patient_id": patient_id, "program_key": program_key, "enrollment_id": enrollment_id},
        )
        return {"enrollment_id": enrollment_id, "program_id": spec.program_id, "program_key": program_key}

    def evaluate_patient_program(
        self,
        *,
        patient_id: str,
        program_key: str,
        owner_actor_id: str,
    ) -> Dict[str, Any]:
        spec = self._thresholds.programs.get(program_key)
        if spec is None:
            raise ValueError("unknown_program")
        readings = self._store.list_readings(patient_id=patient_id, loinc=spec.primary_loinc)
        values = [r.value for r in readings]
        result = detect(values, spec.drift)
        created_alerts: List[Dict[str, Any]] = []
        suppressed: List[Dict[str, str]] = []
        now = self._now_fn()
        now_iso = now.isoformat()
        fatigue = self._thresholds.fatigue

        if self._store.active_snooze(patient_id=patient_id, program_key=program_key, at_iso=now_iso):
            return {
                "program_key": program_key,
                "values_count": len(values),
                "insufficient_baseline": result.insufficient_baseline,
                "alerts": [],
                "suppressed": [{"reason": "snooze_active"}],
                "ewma_tail": result.ewma[-5:] if result.ewma else [],
            }

        day_prefix = now.date().isoformat()
        if self._store.alerts_today_count(patient_id=patient_id, day_prefix=day_prefix) >= fatigue.max_alerts_per_patient_per_day:
            return {
                "program_key": program_key,
                "values_count": len(values),
                "insufficient_baseline": result.insufficient_baseline,
                "alerts": [],
                "suppressed": [{"reason": "max_alerts_per_day"}],
                "ewma_tail": result.ewma[-5:] if result.ewma else [],
            }

        dedupe_since = (now - timedelta(hours=fatigue.dedupe_window_hours)).isoformat()

        for alert in result.alerts:
            dedupe_key = f"{program_key}:{alert.kind}"
            if self._store.recent_alert_with_dedupe_key(
                patient_id=patient_id, dedupe_key=dedupe_key, since_iso=dedupe_since
            ):
                suppressed.append({"reason": "dedupe", "kind": alert.kind})
                continue
            if self._store.alerts_today_count(patient_id=patient_id, day_prefix=day_prefix) >= fatigue.max_alerts_per_patient_per_day:
                suppressed.append({"reason": "max_alerts_per_day", "kind": alert.kind})
                break

            obligation_id: Optional[str] = None
            if self._follow_up is not None:
                finding_id = f"rpm-{patient_id}-{program_key}-{alert.index}-{alert.kind}"
                seeded = self._follow_up.dispatch(
                    {
                        "action": "seed_finding",
                        "finding_id": finding_id,
                        "patient_id": patient_id,
                        "finding_type": "rpm_drift",
                        "conclusion": (
                            f"DRAFT — clinician review required: {spec.display} {alert.kind} "
                            f"({alert.detail})"
                        ),
                        "recommendation": "Review RPM trend vs personal baseline and care-team thresholds.",
                        "revision": 1,
                        "owner_id": owner_actor_id,
                    }
                )
                obligation_id = str((seeded.get("obligation") or {}).get("obligation_id") or "")

            alert_id = self._store.insert_alert(
                patient_id=patient_id,
                program_key=program_key,
                kind=alert.kind,
                reading_index=alert.index,
                value=alert.value,
                detail=alert.detail,
                dedupe_key=dedupe_key,
                obligation_id=obligation_id,
            )
            self._store.append_audit(
                domain="rpm",
                event_type="drift_alert",
                payload={
                    "alert_id": alert_id,
                    "patient_id": patient_id,
                    "program_key": program_key,
                    "kind": alert.kind,
                    "obligation_id": obligation_id,
                },
            )
            created_alerts.append(
                {
                    "alert_id": alert_id,
                    "kind": alert.kind,
                    "detail": alert.detail,
                    "obligation_id": obligation_id,
                    "draft_label": "DRAFT — clinician review required",
                }
            )

        band = _personal_band(values, spec)
        return {
            "program_key": program_key,
            "program_display": spec.display,
            "values_count": len(values),
            "insufficient_baseline": result.insufficient_baseline,
            "personal_band": band,
            "ewma_tail": result.ewma[-30:] if result.ewma else [],
            "values_tail": values[-30:],
            "alerts": created_alerts,
            "suppressed": suppressed,
        }

    def snooze_alerts(
        self,
        *,
        patient_id: str,
        program_key: str,
        hours: int,
        reason: str,
        actor_id: str,
    ) -> Dict[str, Any]:
        if not reason.strip():
            raise ValueError("snooze_reason_required")
        if hours < 1 or hours > 168:
            raise ValueError("snooze_hours_out_of_range")
        until = self._now_fn() + timedelta(hours=hours)
        snooze_id = self._store.set_snooze(
            patient_id=patient_id,
            program_key=program_key,
            reason=reason.strip(),
            until_at=until.isoformat(),
            actor_id=actor_id,
        )
        self._store.append_audit(
            domain="rpm",
            event_type="snooze",
            payload={
                "snooze_id": snooze_id,
                "patient_id": patient_id,
                "program_key": program_key,
                "hours": hours,
            },
        )
        return {"snooze_id": snooze_id, "until_at": until.isoformat()}


def _personal_band(values: Sequence[float], spec: RpmProgramSpec) -> Dict[str, Optional[float]]:
    if len(values) < spec.drift.min_baseline:
        return {"median": None, "low": None, "high": None}
    window = list(values[-spec.drift.baseline_window :])
    if not window:
        return {"median": None, "low": None, "high": None}
    import statistics

    med = statistics.median(window)
    mad = statistics.median([abs(v - med) for v in window])
    rsd = max(1.4826 * mad, 1e-6 + 0.01 * abs(med))
    return {
        "median": med,
        "low": med - 3.0 * rsd,
        "high": med + 3.0 * rsd,
    }
