"""Patient timeline derived from synthetic FHIR bundles — chronological clinical events."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping


def _sort_key(item: Mapping[str, Any]) -> str:
    return str(item.get("occurred_at") or "")


def build_patient_timeline(bundle: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Flatten bundle resources into a clinician-facing timeline (synthetic only)."""
    entries = bundle.get("entry") or []
    events: List[Dict[str, Any]] = []

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        res = entry.get("resource") or {}
        if not isinstance(res, dict):
            continue
        rt = str(res.get("resourceType") or "")
        ref = f"{rt}/{res.get('id', '')}"

        if rt == "Encounter":
            period = res.get("period") or {}
            events.append(
                {
                    "occurred_at": period.get("start") or period.get("end") or "",
                    "type": "encounter",
                    "label": "Ambulatory encounter (synthetic)",
                    "reference": ref,
                    "status": res.get("status"),
                }
            )
        elif rt == "Observation":
            code = ((res.get("code") or {}).get("coding") or [{}])[0]
            qty = res.get("valueQuantity") or {}
            val = qty.get("value")
            unit = qty.get("unit") or ""
            display = code.get("display") or code.get("code")
            events.append(
                {
                    "occurred_at": res.get("effectiveDateTime") or "",
                    "type": "laboratory",
                    "label": f"{display}: {val}{unit}".strip(),
                    "reference": ref,
                    "code": code.get("code"),
                }
            )
        elif rt == "Condition":
            code = ((res.get("code") or {}).get("coding") or [{}])[0]
            events.append(
                {
                    "occurred_at": "",
                    "type": "condition",
                    "label": code.get("display") or code.get("code"),
                    "reference": ref,
                    "clinical_status": ((res.get("clinicalStatus") or {}).get("coding") or [{}])[0].get(
                        "code"
                    ),
                }
            )
        elif rt == "MedicationRequest":
            code = ((res.get("medicationCodeableConcept") or {}).get("coding") or [{}])[0]
            events.append(
                {
                    "occurred_at": "",
                    "type": "medication",
                    "label": code.get("display") or code.get("code"),
                    "reference": ref,
                    "status": res.get("status"),
                }
            )
        elif rt == "AllergyIntolerance":
            code = ((res.get("code") or {}).get("coding") or [{}])[0]
            events.append(
                {
                    "occurred_at": "",
                    "type": "allergy",
                    "label": code.get("display") or code.get("code"),
                    "reference": ref,
                }
            )
        elif rt == "DiagnosticReport":
            code = ((res.get("code") or {}).get("coding") or [{}])[0]
            events.append(
                {
                    "occurred_at": res.get("effectiveDateTime") or "",
                    "type": "radiology",
                    "label": code.get("display") or "Diagnostic report",
                    "reference": ref,
                    "conclusion_preview": str(res.get("conclusion") or "")[:120],
                }
            )

    events.sort(key=_sort_key, reverse=True)
    return events