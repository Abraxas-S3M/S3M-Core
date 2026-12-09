"""Quantity comparison for PET — preserve source values; convert only under tested rules."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

from src.medical.evidence_twin.constants import CONVERSION_RULE_VERSION
from src.medical.evidence_twin.models import QuantityResolution

# Creatinine mass/volume: mg/dL -> mmol/L (tested constant for synthetic reconciliation demos).
_CREATININE_MG_DL_TO_MMOL_L = 88.4


def _extract_quantity(payload: Mapping[str, Any]) -> Dict[str, Any]:
    q = payload.get("quantity") or {}
    return {
        "value": q.get("value"),
        "unit": q.get("unit"),
        "system": q.get("system"),
        "method": q.get("method"),
        "code": q.get("code"),
    }


def compare_quantities(
    left: Mapping[str, Any],
    right: Mapping[str, Any],
    *,
    clinical_field: str,
) -> Tuple[QuantityResolution, Dict[str, Any]]:
    """Compare two observation payloads; never let feed order pick a silent winner."""
    lq = _extract_quantity(left)
    rq = _extract_quantity(right)
    detail: Dict[str, Any] = {
        "clinical_field": clinical_field,
        "left": dict(lq),
        "right": dict(rq),
        "conversion_rule_version": CONVERSION_RULE_VERSION,
        "canonical_selection": "reconciliation_state_not_delivery_order",
    }

    if lq.get("value") is None or rq.get("value") is None:
        detail["note"] = "missing_value_on_one_or_both_sides"
        return "unresolved_missing_value", detail

    if lq.get("method") == "ambiguous" or rq.get("method") == "ambiguous":
        detail["note"] = "method_not_comparable"
        return "unresolved_ambiguous_method", detail

    l_unit = str(lq.get("unit") or "")
    r_unit = str(rq.get("unit") or "")
    l_code = str((lq.get("code") or left.get("loinc") or ""))
    r_code = str((rq.get("code") or right.get("loinc") or ""))

    if clinical_field == "creatinine" and l_code == r_code == "2160-0":
        if l_unit == r_unit:
            lv, rv = float(lq["value"]), float(rq["value"])
            if abs(lv - rv) > 1e-9:
                detail["contradiction"] = {"left": lv, "right": rv, "unit": l_unit}
                return "unresolved_contradiction_preserved", detail
            return "comparable", detail
        if l_unit == "mg/dL" and r_unit == "mmol/L":
            converted = float(lq["value"]) / _CREATININE_MG_DL_TO_MMOL_L
            detail["converted_left_to_mmol_l"] = converted
            if abs(converted - float(rq["value"])) > 0.02:
                detail["contradiction"] = {
                    "left_mmol_l": converted,
                    "right_mmol_l": float(rq["value"]),
                }
                return "unresolved_contradiction_preserved", detail
            return "converted", detail
        if l_unit == "mmol/L" and r_unit == "mg/dL":
            converted = float(rq["value"]) / _CREATININE_MG_DL_TO_MMOL_L
            detail["converted_right_to_mmol_l"] = converted
            if abs(converted - float(lq["value"])) > 0.02:
                detail["contradiction"] = {
                    "left_mmol_l": float(lq["value"]),
                    "right_mmol_l": converted,
                }
                return "unresolved_contradiction_preserved", detail
            return "converted", detail

    if clinical_field == "hba1c" and l_code == r_code == "4548-4" and l_unit == r_unit == "%":
        lv, rv = float(lq["value"]), float(rq["value"])
        if abs(lv - rv) > 1e-9:
            detail["contradiction"] = {"left": lv, "right": rv, "unit": "%"}
            return "unresolved_contradiction_preserved", detail
        return "comparable", detail

    if l_unit != r_unit:
        detail["note"] = "units_not_convertible_under_rule"
        return "unresolved_incompatible_units", detail

    lv, rv = float(lq["value"]), float(rq["value"])
    if abs(lv - rv) > 1e-9:
        detail["contradiction"] = {"left": lv, "right": rv, "unit": l_unit}
        return "unresolved_contradiction_preserved", detail
    return "comparable", detail


def display_quantity(payload: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    q = _extract_quantity(payload)
    if q.get("value") is None and not q.get("unit"):
        return None
    return q