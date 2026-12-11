"""R5 — Personal-baseline drift detection for RPM and labs (reference).

Robust personal baseline (median / MAD over a trailing window) + EWMA for level and
two-sided CUSUM for sustained shifts. Alerts are against the patient's OWN norm and
are additionally checked against care-team absolute thresholds. Returns reasons
so every alert is explainable; requires a minimum baseline before alerting.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import List, Optional, Sequence


@dataclass
class DriftConfig:
    baseline_window: int = 14
    min_baseline: int = 7
    ewma_lambda: float = 0.3
    z_alert: float = 3.0          # robust z for single-reading spike
    cusum_k: float = 0.5          # slack in robust-sd units
    cusum_h: float = 4.0          # decision interval in robust-sd units
    abs_high: Optional[float] = None
    abs_low: Optional[float] = None


@dataclass
class DriftAlert:
    index: int
    kind: str                     # spike_high | spike_low | sustained_rise | sustained_fall | absolute_high | absolute_low
    value: float
    baseline_median: float
    robust_sd: float
    detail: str


@dataclass
class DriftResult:
    alerts: List[DriftAlert] = field(default_factory=list)
    ewma: List[float] = field(default_factory=list)
    insufficient_baseline: bool = False


def detect(values: Sequence[float], cfg: DriftConfig = DriftConfig()) -> DriftResult:
    res = DriftResult()
    if len(values) < cfg.min_baseline + 1:
        res.insufficient_baseline = True
        return res
    s_hi = s_lo = 0.0
    ew = None
    for i, x in enumerate(values):
        if cfg.abs_high is not None and x > cfg.abs_high:
            res.alerts.append(DriftAlert(i, "absolute_high", x, float("nan"), float("nan"), f"above care-team threshold {cfg.abs_high}"))
        if cfg.abs_low is not None and x < cfg.abs_low:
            res.alerts.append(DriftAlert(i, "absolute_low", x, float("nan"), float("nan"), f"below care-team threshold {cfg.abs_low}"))
        ew = x if ew is None else cfg.ewma_lambda * x + (1 - cfg.ewma_lambda) * ew
        res.ewma.append(ew)
        if i < cfg.min_baseline:
            continue
        window = list(values[max(0, i - cfg.baseline_window):i])
        med = statistics.median(window)
        mad = statistics.median([abs(v - med) for v in window])
        rsd = max(1.4826 * mad, 1e-6 + 0.01 * abs(med))  # floor avoids divide-by-zero on flat baselines
        z = (x - med) / rsd
        if z >= cfg.z_alert:
            res.alerts.append(DriftAlert(i, "spike_high", x, med, rsd, f"robust z={z:.1f} vs personal baseline"))
        elif z <= -cfg.z_alert:
            res.alerts.append(DriftAlert(i, "spike_low", x, med, rsd, f"robust z={z:.1f} vs personal baseline"))
        s_hi = max(0.0, s_hi + z - cfg.cusum_k)
        s_lo = max(0.0, s_lo - z - cfg.cusum_k)
        if s_hi > cfg.cusum_h:
            res.alerts.append(DriftAlert(i, "sustained_rise", x, med, rsd, f"CUSUM {s_hi:.1f} > {cfg.cusum_h}"))
            s_hi = 0.0
        if s_lo > cfg.cusum_h:
            res.alerts.append(DriftAlert(i, "sustained_fall", x, med, rsd, f"CUSUM {s_lo:.1f} > {cfg.cusum_h}"))
            s_lo = 0.0
    return res
