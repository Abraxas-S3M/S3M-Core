"""Apply one mapping release to a preserved original field — fail visible on ambiguity."""

from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.medical.evidence_twin.quantities import compare_quantities
from src.medical.fhir.terminology.models import (
    DerivedFieldRepresentation,
    MappingFieldStatus,
    OriginalFieldSnapshot,
    TerminologyMappingRelease,
    TerminologyMappingRule,
)


def _quantize(value: float, decimals: int) -> float:
    if decimals < 0:
        return value
    quant = Decimal("1").scaleb(-decimals)
    return float(Decimal(str(value)).quantize(quant, rounding=ROUND_HALF_UP))


def _apply_unit_rule(
    value: float,
    unit: str,
    unit_rule: Mapping[str, Any],
) -> Tuple[Optional[float], Optional[str], Optional[str]]:
    from_unit = str(unit_rule.get("from_unit") or "")
    to_unit = str(unit_rule.get("to_unit") or "")
    if unit != from_unit:
        return None, None, "unit_mismatch_for_rule"
    op = str(unit_rule.get("operation") or "")
    constant = float(unit_rule.get("constant") or 0)
    if op == "divide" and constant == 0:
        return None, None, "invalid_divisor"
    converted = value / constant if op == "divide" else value
    decimals = int(unit_rule.get("rounding_decimals") or 3)
    return _quantize(converted, decimals), to_unit, None


def extract_original_from_observation(resource: Mapping[str, Any]) -> OriginalFieldSnapshot:
    coding = ((resource.get("code") or {}).get("coding") or [{}])[0]
    qty = resource.get("valueQuantity") or {}
    method = resource.get("method") or {}
    method_code = None
    if isinstance(method, dict):
        mc = (method.get("coding") or [{}])[0]
        method_code = mc.get("code") or mc.get("display")
    value = qty.get("value")
    try:
        num = float(value) if value is not None else None
    except (TypeError, ValueError):
        num = None
    return OriginalFieldSnapshot(
        code=str(coding.get("code") or "") or None,
        code_namespace=str(coding.get("system") or "") or None,
        label=str(coding.get("display") or "") or None,
        value=num,
        unit=str(qty.get("unit") or "") or None,
        method=str(method_code) if method_code else None,
    )


def extract_original_from_diagnostic_report(resource: Mapping[str, Any]) -> OriginalFieldSnapshot:
    coding = ((resource.get("code") or {}).get("coding") or [{}])[0]
    return OriginalFieldSnapshot(
        code=str(coding.get("code") or "") or None,
        code_namespace=str(coding.get("system") or "") or None,
        label=str(coding.get("display") or "") or None,
        value=None,
        unit=None,
        method=None,
    )


def _matching_rules(
    rules: Sequence[TerminologyMappingRule],
    *,
    site_id: str,
    resource_type: str,
    original: OriginalFieldSnapshot,
) -> List[TerminologyMappingRule]:
    matched: List[TerminologyMappingRule] = []
    for rule in rules:
        if rule.site_id != site_id or rule.resource_type != resource_type:
            continue
        if original.code_namespace and original.code_namespace != rule.match_code_namespace:
            continue
        if original.code != rule.match_code:
            continue
        matched.append(rule)
    return matched


def map_original_field(
    *,
    revision_key: str,
    resource_type: str,
    patient_binding_id: str,
    site_id: str,
    original: OriginalFieldSnapshot,
    release: TerminologyMappingRelease,
    intake_key: str,
) -> DerivedFieldRepresentation:
    """Derive normalized representation; never mutate the original snapshot."""
    rules = _matching_rules(release.rules, site_id=site_id, resource_type=resource_type, original=original)
    derived_id = f"drv-{uuid.uuid4().hex[:12]}"
    base = {
        "derived_id": derived_id,
        "revision_key": revision_key,
        "resource_type": resource_type,
        "patient_binding_id": patient_binding_id,
        "site_id": site_id,
        "mapping_release_id": release.release_id,
        "original": original,
    }

    if not rules:
        return DerivedFieldRepresentation(
            **base,
            status="unmapped",
            canonical_code=None,
            canonical_code_namespace=None,
            canonical_label=None,
            canonical_value=None,
            canonical_unit=None,
            canonical_method=None,
            rule_id=None,
            verification=None,
            detail={"intake_key": intake_key, "note": "no_rule_for_site_and_code"},
        )

    if len(rules) > 1:
        return DerivedFieldRepresentation(
            **base,
            status="ambiguous",
            canonical_code=None,
            canonical_code_namespace=None,
            canonical_label=None,
            canonical_value=None,
            canonical_unit=None,
            canonical_method=None,
            rule_id=None,
            verification=None,
            detail={
                "intake_key": intake_key,
                "candidate_rule_ids": [r.rule_id for r in rules],
            },
        )

    rule = rules[0]
    if original.code_namespace and original.code_namespace != rule.match_code_namespace:
        return DerivedFieldRepresentation(
            **base,
            status="incompatible_code_system",
            canonical_code=None,
            canonical_code_namespace=None,
            canonical_label=None,
            canonical_value=None,
            canonical_unit=None,
            canonical_method=None,
            rule_id=rule.rule_id,
            verification=rule.verification,
            detail={"intake_key": intake_key},
        )

    if resource_type == "Observation":
        if original.value is None:
            return DerivedFieldRepresentation(
                **base,
                status="missing_value",
                canonical_code=rule.canonical_code,
                canonical_code_namespace=rule.canonical_code_namespace,
                canonical_label=rule.canonical_label,
                canonical_value=None,
                canonical_unit=None,
                canonical_method=original.method,
                rule_id=rule.rule_id,
                verification=rule.verification,
                detail={"intake_key": intake_key},
            )
        method_rule = rule.method_rule or {}
        supported = [str(m) for m in (method_rule.get("supported_methods") or [])]
        if supported and original.method and original.method not in supported:
            return DerivedFieldRepresentation(
                **base,
                status="incompatible_method",
                canonical_code=rule.canonical_code,
                canonical_code_namespace=rule.canonical_code_namespace,
                canonical_label=rule.canonical_label,
                canonical_value=None,
                canonical_unit=None,
                canonical_method=original.method,
                rule_id=rule.rule_id,
                verification=rule.verification,
                detail={"intake_key": intake_key, "supported_methods": supported},
            )
        canon_value: Optional[float] = original.value
        canon_unit: Optional[str] = original.unit
        unit_detail: Dict[str, Any] = {}
        if rule.unit_rule:
            if not original.unit:
                return DerivedFieldRepresentation(
                    **base,
                    status="incompatible_units",
                    canonical_code=rule.canonical_code,
                    canonical_code_namespace=rule.canonical_code_namespace,
                    canonical_label=rule.canonical_label,
                    canonical_value=None,
                    canonical_unit=None,
                    canonical_method=original.method,
                    rule_id=rule.rule_id,
                    verification=rule.verification,
                    detail={"intake_key": intake_key, "note": "missing_unit"},
                )
            canon_value, canon_unit, err = _apply_unit_rule(original.value, original.unit, rule.unit_rule)
            if err:
                return DerivedFieldRepresentation(
                    **base,
                    status="incompatible_units",
                    canonical_code=rule.canonical_code,
                    canonical_code_namespace=rule.canonical_code_namespace,
                    canonical_label=rule.canonical_label,
                    canonical_value=None,
                    canonical_unit=None,
                    canonical_method=original.method,
                    rule_id=rule.rule_id,
                    verification=rule.verification,
                    detail={"intake_key": intake_key, "unit_error": err},
                )
            unit_detail["unit_conversion"] = dict(rule.unit_rule)
        status: MappingFieldStatus = "mapped"
        group_key = f"{rule.canonical_code}|{canon_unit or ''}"
        return DerivedFieldRepresentation(
            **base,
            status=status,
            canonical_code=rule.canonical_code,
            canonical_code_namespace=rule.canonical_code_namespace,
            canonical_label=rule.canonical_label,
            canonical_value=canon_value,
            canonical_unit=canon_unit,
            canonical_method=original.method,
            rule_id=rule.rule_id,
            verification=rule.verification,
            detail={"intake_key": intake_key, **unit_detail},
            comparable_group_key=group_key if status == "mapped" else None,
        )

    # DiagnosticReport category mapping — no numeric conversion.
    group_key = f"{rule.canonical_code}|category"
    return DerivedFieldRepresentation(
        **base,
        status="mapped",
        canonical_code=rule.canonical_code,
        canonical_code_namespace=rule.canonical_code_namespace,
        canonical_label=rule.canonical_label,
        canonical_value=None,
        canonical_unit=None,
        canonical_method=None,
        rule_id=rule.rule_id,
        verification=rule.verification,
        detail={"intake_key": intake_key, "mapping_kind": "report_category"},
        comparable_group_key=group_key,
    )


def pair_comparability(
    left: DerivedFieldRepresentation,
    right: DerivedFieldRepresentation,
    *,
    clinical_field: str = "creatinine",
) -> Tuple[str, Dict[str, Any]]:
    """Reuse PET quantity comparison policy for cross-site numeric equivalence."""
    if left.status != "mapped" or right.status != "mapped":
        return "not_comparable", {"reason": "mapping_unresolved"}
    if left.canonical_value is None or right.canonical_value is None:
        return "not_comparable", {"reason": "non_numeric_or_missing"}
    left_payload = {
        "loinc": left.canonical_code,
        "quantity": {
            "value": left.canonical_value,
            "unit": left.canonical_unit,
            "method": left.canonical_method,
            "code": left.canonical_code,
        },
    }
    right_payload = {
        "loinc": right.canonical_code,
        "quantity": {
            "value": right.canonical_value,
            "unit": right.canonical_unit,
            "method": right.canonical_method,
            "code": right.canonical_code,
        },
    }
    resolution, detail = compare_quantities(left_payload, right_payload, clinical_field=clinical_field)
    if resolution in ("comparable", "converted"):
        return "comparable", detail
    return "not_comparable", {"quantity_resolution": resolution, **detail}