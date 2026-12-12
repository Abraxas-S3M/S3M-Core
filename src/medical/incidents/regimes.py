"""Load incident reporting regimes from config (counsel-confirmed timers)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

import yaml


@dataclass(frozen=True)
class ReportingClockDef:
    clock_id: str
    label: str
    max_hours_after_discovery: float
    severity_classes: frozenset[str]


@dataclass(frozen=True)
class IncidentRegime:
    regime_id: str
    display_name: str
    status: str
    discovery_starts_clock: bool
    clocks: tuple[ReportingClockDef, ...]


@lru_cache(maxsize=1)
def load_incident_regimes() -> Dict[str, IncidentRegime]:
    path = Path("configs/medical/incident_regimes.yaml")
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: Dict[str, IncidentRegime] = {}
    for regime_id, raw in (data.get("regimes") or {}).items():
        if not isinstance(raw, dict):
            continue
        clocks: List[ReportingClockDef] = []
        for clock in raw.get("clocks") or []:
            if not isinstance(clock, dict):
                continue
            clocks.append(
                ReportingClockDef(
                    clock_id=str(clock["clock_id"]),
                    label=str(clock.get("label") or clock["clock_id"]),
                    max_hours_after_discovery=float(clock.get("max_hours_after_discovery") or 0),
                    severity_classes=frozenset(str(c) for c in (clock.get("severity_classes") or [])),
                )
            )
        out[regime_id] = IncidentRegime(
            regime_id=regime_id,
            display_name=str(raw.get("display_name") or regime_id),
            status=str(raw.get("status") or "confirm_with_counsel"),
            discovery_starts_clock=bool(raw.get("discovery_starts_clock", True)),
            clocks=tuple(clocks),
        )
    return out
