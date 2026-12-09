"""Comparator policy — quantity compatibility rules; confidence never resolves contradictions."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

ARBITRATION_POLICY_VERSION = "medx.evidence_arbitration.v1"

# CT nodule linear measure: allow mm <-> cm under documented conversion.
_MM_PER_CM = 10.0


def compare_measurement_quantities(
    left: Optional[Dict[str, Any]],
    right: Optional[Dict[str, Any]],
    *,
    subject: str,
) -> Tuple[str, Dict[str, Any]]:
    """Return reconciliation outcome and detail; preserve both source values on conflict."""
    detail: Dict[str, Any] = {
        "subject": subject,
        "policy_version": ARBITRATION_POLICY_VERSION,
        "left": left,
        "right": right,
        "canonical_selection": "none_automatic_on_contradiction",
    }
    if left is None or right is None:
        detail["note"] = "missing_observed_value"
        return "missing_value", detail

    lv, l_unit = left.get("value"), str(left.get("unit") or "")
    rv, r_unit = right.get("value"), str(right.get("unit") or "")
    if lv is None or rv is None:
        detail["note"] = "partial_quantity"
        return "missing_value", detail

    try:
        l_f, r_f = float(lv), float(rv)
    except (TypeError, ValueError):
        detail["note"] = "non_numeric_quantity"
        return "incomparable", detail

    if l_unit == r_unit:
        if abs(l_f - r_f) > 1e-9:
            detail["contradiction"] = {"left": l_f, "right": r_f, "unit": l_unit}
            return "contradiction_preserved", detail
        return "comparable_equal", detail

    # Imaging diameter conversion
    if {l_unit, r_unit} == {"mm", "cm"}:
        l_mm = l_f * _MM_PER_CM if l_unit == "cm" else l_f
        r_mm = r_f * _MM_PER_CM if r_unit == "cm" else r_f
        detail["normalized_mm"] = {"left": l_mm, "right": r_mm}
        if abs(l_mm - r_mm) > 1e-6:
            detail["contradiction"] = {"left_mm": l_mm, "right_mm": r_mm}
            return "contradiction_preserved", detail
        return "comparable_converted", detail

    detail["note"] = "units_not_convertible_under_policy"
    return "incompatible_units", detail


def compare_follow_up_intervals(
    left: Optional[Dict[str, Any]],
    right: Optional[Dict[str, Any]],
) -> Tuple[str, Dict[str, Any]]:
    detail: Dict[str, Any] = {
        "policy_version": ARBITRATION_POLICY_VERSION,
        "left": left,
        "right": right,
    }
    if left is None or right is None:
        return "missing_value", detail
    l_unit, r_unit = str(left.get("unit") or ""), str(right.get("unit") or "")
    if l_unit != r_unit or l_unit not in {"month", "months"}:
        detail["note"] = "interval_units_not_comparable"
        return "incompatible_units", detail
    try:
        l_v, r_v = int(left["value"]), int(right["value"])
    except (KeyError, TypeError, ValueError):
        return "incomparable", detail
    if l_v != r_v:
        detail["contradiction"] = {"left_months": l_v, "right_months": r_v}
        return "contradiction_preserved", detail
    return "comparable_equal", detail


def compare_interpretation_text(left: str, right: str) -> Tuple[str, Dict[str, Any]]:
    detail = {"left_excerpt": left, "right_excerpt": right}
    if left.strip() == right.strip():
        return "comparable_equal", detail
    return "text_differs", detail