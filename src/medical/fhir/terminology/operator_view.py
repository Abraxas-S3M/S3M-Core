"""Clinician/operator explanation — original to normalized with source linkage."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.medical.fhir.terminology.models import DerivedFieldRepresentation


def operator_conversion_view(
    derived: DerivedFieldRepresentation,
    *,
    source_revision_key: Optional[str] = None,
    corrected_source_revision_key: Optional[str] = None,
    prior_rule_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Explain how normalization was produced and distinguish:
    - corrected_source: upstream value/code changed at same mapping release
    - mapping_rule_change: derived value changed because rule/release changed
    """
    change_kind = "unchanged"
    if corrected_source_revision_key and corrected_source_revision_key != derived.revision_key:
        change_kind = "corrected_source"
    elif prior_rule_id and prior_rule_id != derived.rule_id:
        change_kind = "mapping_rule_change"

    explanation = {
        "derived_id": derived.derived_id,
        "mapping_release_id": derived.mapping_release_id,
        "status": derived.status,
        "change_kind": change_kind,
        "original": derived.original.to_dict(),
        "normalized": {
            "code": derived.canonical_code,
            "code_namespace": derived.canonical_code_namespace,
            "label": derived.canonical_label,
            "value": derived.canonical_value,
            "unit": derived.canonical_unit,
            "method": derived.canonical_method,
        },
        "rule_id": derived.rule_id,
        "verification": derived.verification.to_dict() if derived.verification else None,
        "source_link": {
            "revision_key": source_revision_key or derived.revision_key,
            "intake_key": (derived.detail or {}).get("intake_key"),
        },
    }
    if derived.status == "unmapped":
        explanation["operator_message"] = "No verified mapping rule covers this site code; observation stays source-coded."
    elif derived.status == "ambiguous":
        explanation["operator_message"] = "Multiple rules match; observations remain separate until curators resolve ambiguity."
    elif derived.status.startswith("incompatible"):
        explanation["operator_message"] = "Mapping cannot establish safe conversion; numeric equivalence is not asserted."
    elif change_kind == "mapping_rule_change":
        explanation["operator_message"] = (
            "Normalized value reflects an updated mapping rule, not a correction at the source system."
        )
    elif change_kind == "corrected_source":
        explanation["operator_message"] = (
            "Normalized value changed because the source observation was corrected; mapping rule unchanged."
        )
    else:
        explanation["operator_message"] = "Normalized field linked to preserved original resource."
    return explanation