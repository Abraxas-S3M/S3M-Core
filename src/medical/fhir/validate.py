"""FHIR R4 bundle validation — legacy full chart and narrow import intake."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

INTAKE_RESOURCE_TYPES = ("Patient", "DiagnosticReport", "Observation")
# Encounter may appear in intake bundles for episode binding; not required for every adapter.
INTAKE_OPTIONAL_RESOURCE_TYPES = ("Encounter",)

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


def validate_intake_bundle_shape(bundle: Mapping[str, Any]) -> List[str]:
    """Validate collection Bundle subset for imported synthetic cases."""
    errors: List[str] = []
    if bundle.get("resourceType") != "Bundle":
        errors.append("resourceType must be Bundle")
    if str(bundle.get("type") or "") != "collection":
        errors.append("bundle.type must be collection for intake")
    entries = bundle.get("entry") or []
    if not isinstance(entries, list) or not entries:
        errors.append("bundle must contain entry list")
        return errors
    types_present: set[str] = set()
    patient_count = 0
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append("entry must be object")
            continue
        res = entry.get("resource") or {}
        if not isinstance(res, dict):
            errors.append("entry.resource required")
            continue
        rt = str(res.get("resourceType") or "")
        if rt:
            types_present.add(rt)
        if rt == "Patient":
            patient_count += 1
            if not str(res.get("id") or "").strip():
                errors.append("Patient.id required")
    if patient_count != 1:
        errors.append("exactly_one_patient_required")
    for required in INTAKE_RESOURCE_TYPES:
        if required not in types_present:
            errors.append(f"missing resourceType:{required}")
    allowed = set(INTAKE_RESOURCE_TYPES) | set(INTAKE_OPTIONAL_RESOURCE_TYPES)
    extra = types_present - allowed
    if extra:
        errors.extend(f"unsupported_resource_type:{t}" for t in sorted(extra))
    return errors


def validate_bundle_import_envelope(envelope: Mapping[str, Any]) -> List[str]:
    """Outer fixture envelope conveys authoritative source and patient binding."""
    errors: List[str] = []
    if str(envelope.get("medx_intake_envelope") or "") != "1":
        errors.append("medx_intake_envelope must be '1'")
    for field in ("source_adapter_id", "patient_binding_id", "import_idempotency_key"):
        if not str(envelope.get(field) or "").strip():
            errors.append(f"missing:{field}")
    if not isinstance(envelope.get("bundle"), dict):
        errors.append("bundle must be object")
    return errors