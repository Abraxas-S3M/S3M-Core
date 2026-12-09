"""Patient 360 dashboard assembly from synthetic FHIR bundles."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from src.medical.fhir.synthetic import SyntheticPatientBundle, generate_synthetic_bundle
from src.medical.fhir.validate import validate_bundle_minimum


def _first(entries: List[Mapping[str, Any]], resource_type: str) -> Optional[Dict[str, Any]]:
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == resource_type:
            return res
    return None


def build_patient_360(*, seed: int = 42) -> Dict[str, Any]:
    synthetic = generate_synthetic_bundle(seed)
    errors = validate_bundle_minimum(synthetic.bundle)
    if errors:
        raise ValueError(f"invalid synthetic bundle: {errors}")
    entries = synthetic.bundle.get("entry") or []
    patient = _first(entries, "Patient") or {}
    names = patient.get("name") or [{}]
    display_name = " ".join(
        filter(None, [(names[0].get("given") or [""])[0], names[0].get("family", "")])
    ).strip()

    labs = []
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "Observation":
            code = ((res.get("code") or {}).get("coding") or [{}])[0]
            qty = res.get("valueQuantity") or {}
            labs.append(
                {
                    "code": code.get("code"),
                    "display": code.get("display"),
                    "value": qty.get("value"),
                    "unit": qty.get("unit"),
                    "effective": res.get("effectiveDateTime"),
                }
            )

    conditions = []
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "Condition":
            code = ((res.get("code") or {}).get("coding") or [{}])[0]
            conditions.append({"code": code.get("code"), "display": code.get("display")})

    medications = []
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "MedicationRequest":
            code = ((res.get("medicationCodeableConcept") or {}).get("coding") or [{}])[0]
            medications.append(
                {
                    "code": code.get("code"),
                    "display": code.get("display"),
                    "status": res.get("status"),
                    "dosage": ((res.get("dosageInstruction") or [{}])[0]).get("text"),
                }
            )

    allergies = []
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "AllergyIntolerance":
            code = ((res.get("code") or {}).get("coding") or [{}])[0]
            allergies.append({"code": code.get("code"), "display": code.get("display")})

    rad = _first(entries, "DiagnosticReport") or {}
    history = {
        "encounters": [
            {
                "id": (_first(entries, "Encounter") or {}).get("id"),
                "period": (_first(entries, "Encounter") or {}).get("period"),
            }
        ],
        "conditions": conditions,
    }

    return {
        "synthetic_label": synthetic.synthetic_label,
        "seed": seed,
        "patient_id": synthetic.patient_id,
        "demographics": {
            "display_name": display_name,
            "gender": patient.get("gender"),
            "birth_date": patient.get("birthDate"),
        },
        "medical_history": history,
        "laboratory_results": labs,
        "medications": medications,
        "allergies": allergies,
        "radiology_summary": {
            "effective": rad.get("effectiveDateTime"),
            "conclusion": rad.get("conclusion"),
        },
        "fhir_bundle_type": synthetic.bundle.get("type"),
        "provenance": {
            "source": "medx_synthetic_generator",
            "model_version": "deterministic_baseline_v1",
            "inference_executed": False,
        },
    }


def load_bundle(seed: int = 42) -> SyntheticPatientBundle:
    return generate_synthetic_bundle(seed)