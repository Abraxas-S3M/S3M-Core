"""FHIR bundle helpers for demo06 authoritative PET projection."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from src.medical.forecast.constants import HBA1C_LOINC


def hba1c_observations_from_bundle(bundle: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Collect synthetic HbA1c Observation resources from a collection Bundle."""
    out: List[Dict[str, Any]] = []
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") != "Observation":
            continue
        codings = (res.get("code") or {}).get("coding") or []
        if not any(str(c.get("code") or "") == HBA1C_LOINC for c in codings):
            continue
        qty = res.get("valueQuantity") or {}
        value = qty.get("value")
        if value is None:
            continue
        meta = res.get("meta") or {}
        out.append(
            {
                "upstream_id": str(res.get("id") or "obs-hba1c"),
                "upstream_version": str(meta.get("versionId") or "1"),
                "effective": str(res.get("effectiveDateTime") or "2026-02-20"),
                "value": float(value),
                "unit": str(qty.get("unit") or "%"),
            }
        )
    return out


def conclusion_from_bundle(bundle: Dict[str, Any]) -> str:
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "DiagnosticReport":
            return str(res.get("conclusion") or "")
    return ""


def pet_hba1c_payload(*, value: float, unit: str = "%") -> Dict[str, Any]:
    """Canonical PET payload shape shared by forecast ledger and personal baseline fences."""
    return {
        "loinc": HBA1C_LOINC,
        "display": "SYNTHETIC HbA1c from demo06 FHIR intake",
        "quantity": {"value": value, "unit": unit},
    }