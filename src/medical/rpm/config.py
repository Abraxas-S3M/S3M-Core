"""Load RPM program thresholds and billing rules from packaged YAML configs."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from src.medical.rpm.personal_baseline_drift import DriftConfig

_CONFIG_ROOT = Path(__file__).resolve().parents[3] / "configs" / "medical"


@dataclass(frozen=True)
class RpmProgramSpec:
    program_key: str
    program_id: str
    display: str
    primary_loinc: str
    drift: DriftConfig


@dataclass(frozen=True)
class AlertFatiguePolicy:
    dedupe_window_hours: int
    max_alerts_per_patient_per_day: int


@dataclass(frozen=True)
class RpmThresholdsDocument:
    version: str
    fatigue: AlertFatiguePolicy
    programs: Dict[str, RpmProgramSpec]
    loinc_to_program: Dict[str, str]

    def program_for_loinc(self, loinc: str) -> Optional[RpmProgramSpec]:
        key = self.loinc_to_program.get(loinc)
        if not key:
            return None
        return self.programs.get(key)


@dataclass(frozen=True)
class BillingCodeRule:
    code: str
    display: str
    kind: str
    params: Dict[str, Any]


@dataclass(frozen=True)
class RpmBillingRulesDocument:
    version: str
    effective_from: str
    codes: Dict[str, BillingCodeRule]


def _drift_from_dict(raw: Dict[str, Any], *, abs_high: Any, abs_low: Any) -> DriftConfig:
    return DriftConfig(
        baseline_window=int(raw.get("baseline_window", 14)),
        min_baseline=int(raw.get("min_baseline", 7)),
        ewma_lambda=float(raw.get("ewma_lambda", 0.3)),
        z_alert=float(raw.get("z_alert", 3.0)),
        cusum_k=float(raw.get("cusum_k", 0.5)),
        cusum_h=float(raw.get("cusum_h", 4.0)),
        abs_high=float(abs_high) if abs_high is not None else None,
        abs_low=float(abs_low) if abs_low is not None else None,
    )


def load_rpm_thresholds(path: Optional[Path] = None) -> RpmThresholdsDocument:
    cfg_path = path or (_CONFIG_ROOT / "rpm_program_thresholds.yaml")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("invalid_rpm_thresholds")
    fatigue_raw = raw.get("alert_fatigue") or {}
    fatigue = AlertFatiguePolicy(
        dedupe_window_hours=int(fatigue_raw.get("dedupe_window_hours", 12)),
        max_alerts_per_patient_per_day=int(fatigue_raw.get("max_alerts_per_patient_per_day", 5)),
    )
    programs: Dict[str, RpmProgramSpec] = {}
    loinc_to_program: Dict[str, str] = {}
    for key, entry in (raw.get("programs") or {}).items():
        if not isinstance(entry, dict):
            continue
        drift = _drift_from_dict(
            entry.get("drift") or {},
            abs_high=entry.get("abs_high"),
            abs_low=entry.get("abs_low"),
        )
        loinc = str(entry.get("primary_loinc") or "").strip()
        spec = RpmProgramSpec(
            program_key=str(key),
            program_id=str(entry.get("program_id") or key),
            display=str(entry.get("display") or key),
            primary_loinc=loinc,
            drift=drift,
        )
        programs[str(key)] = spec
        if loinc:
            loinc_to_program[loinc] = str(key)
    version = str(raw.get("version") or "").strip()
    if not version or not programs:
        raise ValueError("invalid_rpm_thresholds")
    return RpmThresholdsDocument(
        version=version,
        fatigue=fatigue,
        programs=programs,
        loinc_to_program=loinc_to_program,
    )


def load_rpm_billing_rules(path: Optional[Path] = None) -> RpmBillingRulesDocument:
    cfg_path = path or (_CONFIG_ROOT / "rpm_billing_rules.yaml")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("invalid_rpm_billing_rules")
    codes: Dict[str, BillingCodeRule] = {}
    for code, entry in (raw.get("codes") or {}).items():
        if not isinstance(entry, dict):
            continue
        params = {k: v for k, v in entry.items() if k not in ("display", "kind")}
        codes[str(code)] = BillingCodeRule(
            code=str(code),
            display=str(entry.get("display") or code),
            kind=str(entry.get("kind") or ""),
            params=params,
        )
    version = str(raw.get("version") or "").strip()
    effective_from = str(raw.get("effective_from") or "").strip()
    if not version or not codes:
        raise ValueError("invalid_rpm_billing_rules")
    return RpmBillingRulesDocument(version=version, effective_from=effective_from, codes=codes)


@lru_cache(maxsize=1)
def get_rpm_thresholds() -> RpmThresholdsDocument:
    return load_rpm_thresholds()


@lru_cache(maxsize=1)
def get_rpm_billing_rules() -> RpmBillingRulesDocument:
    return load_rpm_billing_rules()
