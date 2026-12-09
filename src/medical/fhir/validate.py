"""Minimal FHIR R4 bundle validation for synthetic Patient 360."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

REQUIRED_RESOURCE_TYPES = (
    "Patient",
    "Encounter",
    "Observation",
    "Condition",
    "MedicationRequest",
    "AllergyIntolerance",
    "DiagnosticReport",
)


def validate_bundle_minimum(bundle: Mapping[str, Any]) -> List[str]:
    errors: List[str] = []
    if bundle.get("resourceType") != "Bundle":
        errors.append("resourceType must be Bundle")
    if str(bundle.get("type") or "") not in {"collection", "searchset", "document"}:
        errors.append("bundle.type must be collection, searchset, or document")
    entries = bundle.get("entry") or []
    if not isinstance(entries, list) or not entries:
        errors.append("bundle must contain entry list")
        return errors
    types_present = set()
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append("entry must be object")
            continue
        res = entry.get("resource") or {}
        if isinstance(res, dict):
            rt = str(res.get("resourceType") or "")
            if rt:
                types_present.add(rt)
    for required in REQUIRED_RESOURCE_TYPES:
        if required not in types_present:
            errors.append(f"missing resourceType:{required}")
    patient = _first_resource(entries, "Patient")
    if patient is not None and not str(patient.get("id") or "").strip():
        errors.append("Patient.id required")
    return errors


def _first_resource(entries: Sequence[Any], resource_type: str) -> Dict[str, Any] | None:
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == resource_type:
            return res
    return None