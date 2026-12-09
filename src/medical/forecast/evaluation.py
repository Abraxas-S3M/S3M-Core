"""Cohort-level synthetic evaluation — denominators and calibration for resolved outcomes only."""

from __future__ import annotations

import json
from typing import Any, Dict, List

from src.medical.forecast.models import OutcomeLinkageState


def cohort_synthetic_evaluation(rows: List[Any]) -> Dict[str, Any]:
    by_forecast: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        fid = str(row["forecast_id"])
        by_forecast.setdefault(
            fid,
            {
                "forecast_id": fid,
                "score": row["score"],
                "abstention_reason": row["abstention_reason"],
                "outcomes": [],
            },
        )
        if row["outcome_record_id"]:
            obs = row["observed_value_json"]
            by_forecast[fid]["outcomes"].append(
                {
                    "outcome_record_id": str(row["outcome_record_id"]),
                    "linkage_state": str(row["linkage_state"]),
                    "observed_value": json.loads(obs) if obs else None,
                    "brier_contribution": row["brier_contribution"],
                }
            )

    eligible = 0
    observed = 0
    not_yet_due = 0
    incomplete = 0
    inapplicable = 0
    brier_terms: List[float] = []

    for meta in by_forecast.values():
        eligible += 1
        states = {o["linkage_state"] for o in meta["outcomes"]}
        if not meta["outcomes"]:
            not_yet_due += 1
            continue
        if OutcomeLinkageState.OBSERVED.value in states:
            observed += 1
            latest = [o for o in meta["outcomes"] if o["linkage_state"] == OutcomeLinkageState.OBSERVED.value][-1]
            if meta["score"] is not None and latest.get("brier_contribution") is not None:
                brier_terms.append(float(latest["brier_contribution"]))
        elif OutcomeLinkageState.FOLLOW_UP_INCOMPLETE.value in states:
            incomplete += 1
        elif OutcomeLinkageState.INAPPLICABLE.value in states:
            inapplicable += 1
        elif OutcomeLinkageState.NOT_YET_DUE.value in states:
            not_yet_due += 1

    mean_brier = sum(brier_terms) / len(brier_terms) if brier_terms else None
    return {
        "synthetic_cohort_evaluation": True,
        "denominator_forecasts": eligible,
        "outcome_completeness": {
            "observed": observed,
            "not_yet_due": not_yet_due,
            "follow_up_incomplete": incomplete,
            "inapplicable": inapplicable,
        },
        "calibration": {
            "metric": "brier_score",
            "eligible_observations": len(brier_terms),
            "value": round(mean_brier, 6) if mean_brier is not None else None,
            "unresolved_horizons_excluded": not_yet_due + incomplete,
        },
        "note": "Unresolved horizons are not scored as if outcomes were known.",
    }