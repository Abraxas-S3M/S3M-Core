"""Patient 360 dashboard assembly from synthetic FHIR bundles."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from src.medical.evidence import build_clinical_evidence
from src.medical.fhir.backend import fhir_backend_summary, get_primary_fhir_backend
from src.medical.fhir.timeline import build_patient_timeline
from src.medical.fhir.synthetic import SyntheticPatientBundle, generate_synthetic_bundle
from src.medical.fhir.validate import validate_bundle_minimum
from src.medical.integrations.catalog import integration_snapshot


def _first(entries: List[Mapping[str, Any]], resource_type: str) -> Optional[Dict[str, Any]]:
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == resource_type:
            return res
    return None


def _collect_resources(entries: List[Mapping[str, Any]], resource_type: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == resource_type:
            out.append(res)
    return out


def build_patient_360(*, seed: int = 42) -> Dict[str, Any]:
    backend = get_primary_fhir_backend()
    synthetic = backend.read_synthetic_bundle(seed=seed)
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
    for res in _collect_resources(entries, "Observation"):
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
    for res in _collect_resources(entries, "Condition"):
        code = ((res.get("code") or {}).get("coding") or [{}])[0]
        conditions.append({"code": code.get("code"), "display": code.get("display")})

    medications = []
    for res in _collect_resources(entries, "MedicationRequest"):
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
    for res in _collect_resources(entries, "AllergyIntolerance"):
        code = ((res.get("code") or {}).get("coding") or [{}])[0]
        allergies.append({"code": code.get("code"), "display": code.get("display")})

    rad_reports = []
    for res in _collect_resources(entries, "DiagnosticReport"):
        code = ((res.get("code") or {}).get("coding") or [{}])[0]
        rad_reports.append(
            {
                "id": res.get("id"),
                "code": code.get("code"),
                "display": code.get("display"),
                "effective": res.get("effectiveDateTime"),
                "conclusion": res.get("conclusion"),
                "status": res.get("status"),
            }
        )

    encounters = []
    for res in _collect_resources(entries, "Encounter"):
        encounters.append(
            {
                "id": res.get("id"),
                "status": res.get("status"),
                "period": res.get("period"),
            }
        )

    history = {
        "encounters": encounters,
        "conditions": conditions,
    }

    integrations = integration_snapshot(patient_id=synthetic.patient_id)
    timeline = build_patient_timeline(synthetic.bundle)

    dashboard_core = {
        "synthetic_label": synthetic.synthetic_label,
        "seed": seed,
        "patient_id": synthetic.patient_id,
        "demographics": {
            "display_name": display_name,
            "gender": patient.get("gender"),
            "birth_date": patient.get("birthDate"),
        },
        "medical_history": history,
        "patient_timeline": timeline,
        "laboratory_results": labs,
        "medications": medications,
        "allergies": allergies,
        "radiology_summary": {
            "effective": (rad_reports[0] if rad_reports else {}).get("effective"),
            "conclusion": (rad_reports[0] if rad_reports else {}).get("conclusion"),
        },
        "radiology_reports": rad_reports,
        "fhir_bundle_type": synthetic.bundle.get("type"),
        "fhir_backend": {
            **fhir_backend_summary(),
            "active_descriptor": backend.descriptor().to_dict(),
        },
        "integration_snapshot": integrations,
        "provenance": {
            "source": "medx_synthetic_generator",
            "model_version": "deterministic_baseline_v1",
            "inference_executed": False,
        },
    }
    dashboard_core["clinical_evidence"] = build_clinical_evidence(
        dashboard_core, integration_snapshot=integrations
    )
    return dashboard_core


def load_bundle(seed: int = 42) -> SyntheticPatientBundle:
    return generate_synthetic_bundle(seed)