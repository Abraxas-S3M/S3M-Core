"""Load versioned operational scorecard policy — fail closed to cohort suppression defaults."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import yaml

from src.medical.imaging_operational.constants import POLICY_PATH


@dataclass(frozen=True)
class OperationalScorecardPolicy:
    policy_version: str
    service_line_id: str
    metric_family: str
    excluded_families: frozenset[str]
    time_window_days: int
    suppression_threshold: int
    paused_exclude_numerator: bool
    paused_count_denominator: bool
    missing_exclude_numerator: bool
    missing_include_denominator: bool
    raw_metrics: Dict[str, Any]

    def metric_formula(self, metric_id: str) -> str:
        block = (self.raw_metrics.get("metrics") or {}).get(metric_id) or {}
        return str(block.get("formula") or "")

    def metric_denominator(self, metric_id: str) -> str:
        block = (self.raw_metrics.get("metrics") or {}).get(metric_id) or {}
        return str(block.get("denominator") or "")

    def metric_unit(self, metric_id: str) -> str:
        block = (self.raw_metrics.get("metrics") or {}).get(metric_id) or {}
        return str(block.get("unit") or "count")


@lru_cache(maxsize=2)
def load_operational_scorecard_policy(path: str | None = None) -> OperationalScorecardPolicy:
    p = Path(path) if path else POLICY_PATH
    if not p.is_file():
        raise FileNotFoundError(f"operational scorecard policy missing: {p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    paused = data.get("paused_handling") or {}
    missing = data.get("missing_data_handling") or {}
    return OperationalScorecardPolicy(
        policy_version=str(data.get("policy_version") or ""),
        service_line_id=str(data.get("service_line_id") or ""),
        metric_family=str(data.get("metric_family") or ""),
        excluded_families=frozenset(str(x) for x in (data.get("excluded_families") or [])),
        time_window_days=int(data.get("time_window_days") or 90),
        suppression_threshold=int(data.get("suppression_threshold") or 5),
        paused_exclude_numerator=bool(paused.get("exclude_from_elapsed_numerator", True)),
        paused_count_denominator=bool(paused.get("still_count_in_denominator", False)),
        missing_exclude_numerator=bool(missing.get("exclude_from_numerator", True)),
        missing_include_denominator=bool(missing.get("include_in_denominator", True)),
        raw_metrics=data,
    )