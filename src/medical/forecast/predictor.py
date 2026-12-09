"""Deterministic synthetic predictor — simulated outcome probability, fixed rehearsal horizon."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from src.medical.forecast.constants import (
    DEFAULT_PRODUCER_ID,
    DEFAULT_PRODUCER_VERSION,
    HBA1C_LOINC,
    REFERENCE_BAND_UPPER,
)
from src.medical.forecast.models import InputCoverage


@dataclass(frozen=True)
class PredictorOutput:
    score: Optional[float]
    abstention_reason: Optional[str]
    feature_trace: Dict[str, Any]


def _latest_hba1c(evidence: List[Dict[str, Any]]) -> Optional[float]:
    latest: Optional[tuple[int, float]] = None
    for row in evidence:
        payload = row.get("payload") or {}
        if str(payload.get("loinc") or "") != HBA1C_LOINC:
            continue
        qty = payload.get("quantity") or {}
        val = qty.get("value")
        if val is None:
            continue
        seq = int(row.get("commit_seq") or 0)
        latest = (seq, float(val)) if latest is None or seq >= latest[0] else latest
    return latest[1] if latest else None


def synthetic_deterministic_predict(
    *,
    evidence: List[Dict[str, Any]],
    baseline: Dict[str, Any],
    coverage: InputCoverage,
) -> PredictorOutput:
    """
    Map latest fenced HbA1c and personal baseline delta to a probability in (0,1).
    No clinical thresholds or recommended actions are emitted — score is for evaluation only.
    """
    if coverage.observation_count < 1:
        return PredictorOutput(
            score=None,
            abstention_reason="no qualifying observations at checkpoint",
            feature_trace={"producer": DEFAULT_PRODUCER_ID},
        )
    latest = _latest_hba1c(evidence)
    baseline_val = baseline.get("value")
    if latest is None or baseline_val is None:
        return PredictorOutput(
            score=None,
            abstention_reason="hba1c feature or baseline unavailable",
            feature_trace={"latest": latest, "baseline": baseline_val},
        )
    delta = latest - float(baseline_val)
    # Deterministic logistic-shaped mapping anchored on synthetic reference band.
    x = (latest - REFERENCE_BAND_UPPER) * 0.45 + delta * 0.35
    score = 1.0 / (1.0 + pow(2.718281828, -x))
    score = round(min(0.999, max(0.001, score)), 6)
    return PredictorOutput(
        score=score,
        abstention_reason=None,
        feature_trace={
            "producer_id": DEFAULT_PRODUCER_ID,
            "producer_version": DEFAULT_PRODUCER_VERSION,
            "latest_hba1c": latest,
            "baseline_hba1c": baseline_val,
            "delta": round(delta, 4),
            "reference_band_upper_outcome_only": REFERENCE_BAND_UPPER,
        },
    )