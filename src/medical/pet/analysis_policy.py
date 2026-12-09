"""Explicit PET baseline analysis policy — code, unit, method, count, span, freshness."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


def _parse_iso(ts: str) -> datetime:
    normalized = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass(frozen=True)
class SeriesAnalysisPolicy:
    measurement_code: str
    display: str
    compatible_codes: frozenset[str]
    compatible_units: frozenset[str]
    compatible_method_codes: frozenset[str]
    min_eligible_count: int
    min_time_span_days: int
    max_staleness_days: int
    late_result_grace_days: int
    duplicate_effective_tolerance_hours: int


@dataclass(frozen=True)
class PersonalBaselinePolicy:
    policy_version: str
    description: str
    default_measurement_code: str
    series: Dict[str, SeriesAnalysisPolicy]

    def series_for(self, measurement_code: str) -> Optional[SeriesAnalysisPolicy]:
        return self.series.get(measurement_code)


_DEFAULT_CONFIG = (
    Path(__file__).resolve().parents[3] / "configs" / "medical" / "medx_personal_baseline_policy.yaml"
)


def load_personal_baseline_policy(path: Optional[Path] = None) -> PersonalBaselinePolicy:
    cfg_path = path or _DEFAULT_CONFIG
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("invalid_baseline_policy")
    series_map: Dict[str, SeriesAnalysisPolicy] = {}
    for entry in raw.get("series") or []:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("measurement_code") or "").strip()
        if not code:
            continue
        methods = entry.get("compatible_method_codes") or []
        series_map[code] = SeriesAnalysisPolicy(
            measurement_code=code,
            display=str(entry.get("display") or code),
            compatible_codes=frozenset(str(c) for c in (entry.get("compatible_codes") or [code])),
            compatible_units=frozenset(str(u) for u in (entry.get("compatible_units") or [])),
            compatible_method_codes=frozenset(str(m) for m in methods),
            min_eligible_count=int(entry.get("min_eligible_count", 3)),
            min_time_span_days=int(entry.get("min_time_span_days", 90)),
            max_staleness_days=int(entry.get("max_staleness_days", 180)),
            late_result_grace_days=int(entry.get("late_result_grace_days", 14)),
            duplicate_effective_tolerance_hours=int(entry.get("duplicate_effective_tolerance_hours", 24)),
        )
    version = str(raw.get("policy_version") or "").strip()
    if not version or not series_map:
        raise ValueError("invalid_baseline_policy")
    return PersonalBaselinePolicy(
        policy_version=version,
        description=str(raw.get("description") or ""),
        default_measurement_code=str(raw.get("default_measurement_code") or next(iter(series_map))),
        series=series_map,
    )


def freshness_flags(
    *,
    last_effective_at: str,
    last_received_at: str,
    checkpoint_at: str,
    policy: SeriesAnalysisPolicy,
) -> Dict[str, Any]:
    """Classify stale input, late results, and coverage relative to checkpoint."""
    ckpt = _parse_iso(checkpoint_at)
    effective = _parse_iso(last_effective_at)
    received = _parse_iso(last_received_at)
    age_days = (ckpt - effective).total_seconds() / 86400.0
    receipt_lag_days = (received - effective).total_seconds() / 86400.0
    stale = age_days > policy.max_staleness_days
    late_result = receipt_lag_days > policy.late_result_grace_days
    return {
        "days_since_last_effective": round(age_days, 2),
        "receipt_lag_days": round(receipt_lag_days, 2),
        "stale_input": stale,
        "late_result": late_result,
        "max_staleness_days": policy.max_staleness_days,
        "late_result_grace_days": policy.late_result_grace_days,
    }


def span_covers_min_days(effective_times: List[str], min_days: int) -> bool:
    if len(effective_times) < 2:
        return False
    parsed = sorted(_parse_iso(t) for t in effective_times)
    return (parsed[-1] - parsed[0]).days >= min_days