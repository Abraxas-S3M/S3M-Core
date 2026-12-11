"""Extract medication lines from synthetic FHIR MedicationRequest / MedicationStatement resources."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.med_rec.constants import (
    RXNORM_SYSTEM,
    SOURCE_EHR_REQUEST,
    SOURCE_EHR_STATEMENT,
)


def _coding_from_resource(resource: Dict[str, Any]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    concept = resource.get("medicationCodeableConcept") or resource.get("medicationReference") or {}
    if not isinstance(concept, dict):
        return None, None, None
    codings = concept.get("coding") or []
    if not codings and concept.get("reference"):
        return None, None, str(concept.get("display") or concept.get("reference"))
    for row in codings:
        if not isinstance(row, dict):
            continue
        system = str(row.get("system") or "")
        code = row.get("code")
        display = row.get("display")
        if system == RXNORM_SYSTEM and code:
            return str(code), str(display or ""), system
    first = codings[0] if codings else {}
    if isinstance(first, dict):
        return (
            str(first.get("code") or "") or None,
            str(first.get("display") or "") or None,
            str(first.get("system") or "") or None,
        )
    return None, None, None


def _dose_text(resource: Dict[str, Any]) -> Optional[str]:
    dosage = resource.get("dosageInstruction") or resource.get("dosage") or []
    if isinstance(dosage, dict):
        dosage = [dosage]
    if not dosage:
        return None
    first = dosage[0] if isinstance(dosage, list) else {}
    if not isinstance(first, dict):
        return None
    text = first.get("text")
    if text:
        return str(text)
    dose = ((first.get("doseAndRate") or [{}])[0] or {}).get("doseQuantity") or {}
    if isinstance(dose, dict) and dose.get("value") is not None:
        unit = dose.get("unit") or ""
        return f"{dose.get('value')} {unit}".strip()
    return None


def _line_from_resource(resource: Dict[str, Any], *, default_source: str) -> Dict[str, Any]:
    rxcui, display, _ = _coding_from_resource(resource)
    resource_type = str(resource.get("resourceType") or "")
    source = SOURCE_EHR_REQUEST if resource_type == "MedicationRequest" else SOURCE_EHR_STATEMENT
    if default_source:
        source = default_source
    line_id = str(resource.get("id") or f"med-{uuid4().hex[:12]}")
    status = str(resource.get("status") or "unknown")
    return {
        "line_id": line_id,
        "source": source,
        "status": status,
        "rxcui": rxcui,
        "display_name": display or rxcui or "unknown medication",
        "dose_text": _dose_text(resource),
        "raw_resource_type": resource_type or "MedicationRequest",
    }


def extract_medication_lines(resources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Mission: turn FHIR medication resources into comparable reconciliation rows."""
    out: List[Dict[str, Any]] = []
    for res in resources:
        if not isinstance(res, dict):
            continue
        rt = str(res.get("resourceType") or "")
        if rt not in {"MedicationRequest", "MedicationStatement"}:
            continue
        out.append(_line_from_resource(res, default_source=""))
    return out


def extract_pharmacy_dispense_lines(dispenses: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from src.medical.med_rec.constants import SOURCE_PHARMACY_DISPENSE

    out: List[Dict[str, Any]] = []
    for row in dispenses:
        if not isinstance(row, dict):
            continue
        line_id = str(row.get("dispense_id") or f"disp-{uuid4().hex[:10]}")
        out.append(
            {
                "line_id": line_id,
                "source": SOURCE_PHARMACY_DISPENSE,
                "status": str(row.get("status") or "completed"),
                "rxcui": row.get("rxcui"),
                "display_name": str(row.get("display_name") or row.get("drug_name") or "unknown"),
                "dose_text": row.get("dose_text"),
                "quantity": row.get("quantity"),
            }
        )
    return out
