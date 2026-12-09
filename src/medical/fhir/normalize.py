"""Projection-only normalization for imported FHIR resources — originals preserved separately."""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Mapping, Optional

from src.medical.fhir.references import ResolvedReference


def preserve_original_resource(resource: Mapping[str, Any]) -> Dict[str, Any]:
    """Deep copy so stored payload is immutable after intake processing."""
    return copy.deepcopy(dict(resource))


def normalize_observation_projection(
    resource: Mapping[str, Any],
    *,
    subject_resolved: Optional[ResolvedReference],
) -> Dict[str, Any]:
    """Flatten Observation fields for timeline and lab panels without mutating the original."""
    code = ((resource.get("code") or {}).get("coding") or [{}])[0]
    qty = resource.get("valueQuantity")
    effective = resource.get("effectiveDateTime")
    if effective is None:
        effective = _missing_marker("effectiveDateTime")
    value = None
    unit = None
    if isinstance(qty, dict):
        value = qty.get("value")
        unit = qty.get("unit")
    else:
        value = _missing_marker("valueQuantity")
    return {
        "resource_type": "Observation",
        "upstream_id": resource.get("id"),
        "status": resource.get("status"),
        "code": code.get("code"),
        "display": code.get("display"),
        "effective": effective,
        "value": value,
        "unit": unit,
        "subject_revision": (subject_resolved.immutable_revision_key if subject_resolved else None),
        "evidence_locator": _observation_locator(resource),
    }


def normalize_diagnostic_report_projection(
    resource: Mapping[str, Any],
    *,
    subject_resolved: Optional[ResolvedReference],
    result_revisions: List[str],
) -> Dict[str, Any]:
    """Anchor demonstration text to DiagnosticReport.conclusion per MEDX locator policy."""
    code = ((resource.get("code") or {}).get("coding") or [{}])[0]
    effective = resource.get("effectiveDateTime")
    if effective is None:
        effective = _missing_marker("effectiveDateTime")
    conclusion = resource.get("conclusion")
    if conclusion is None:
        conclusion = _missing_marker("conclusion")
    meta = resource.get("meta") or {}
    version_id = meta.get("versionId") if isinstance(meta, dict) else None
    return {
        "resource_type": "DiagnosticReport",
        "upstream_id": resource.get("id"),
        "status": resource.get("status"),
        "code": code.get("code"),
        "display": code.get("display"),
        "effective": effective,
        "conclusion": conclusion,
        "meta_version_id": version_id,
        "subject_revision": (subject_resolved.immutable_revision_key if subject_resolved else None),
        "result_revisions": list(result_revisions),
        "evidence_locator": _diagnostic_report_conclusion_locator(resource),
    }


def normalize_patient_projection(resource: Mapping[str, Any]) -> Dict[str, Any]:
    names = resource.get("name") or [{}]
    name0 = names[0] if names else {}
    given = (name0.get("given") or [""])[0] if isinstance(name0, dict) else ""
    family = name0.get("family") if isinstance(name0, dict) else ""
    return {
        "resource_type": "Patient",
        "upstream_id": resource.get("id"),
        "display_name": " ".join(filter(None, [given, family])).strip(),
        "gender": resource.get("gender"),
        "birth_date": resource.get("birthDate") or _missing_marker("birthDate"),
    }


def _missing_marker(field: str) -> Dict[str, Any]:
    return {"medx:missing": True, "field": field}


def _diagnostic_report_conclusion_locator(resource: Mapping[str, Any]) -> Dict[str, Any]:
    rid = str(resource.get("id") or "")
    return {
        "resourceType": "DiagnosticReport",
        "id": rid,
        "path": "conclusion",
        "span": "DiagnosticReport.conclusion",
    }


def _observation_locator(resource: Mapping[str, Any]) -> Dict[str, Any]:
    rid = str(resource.get("id") or "")
    return {
        "resourceType": "Observation",
        "id": rid,
        "path": "valueQuantity",
        "span": "Observation.valueQuantity",
    }