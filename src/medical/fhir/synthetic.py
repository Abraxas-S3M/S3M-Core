"""Reproducible synthetic FHIR R4 patient bundles — labeled synthetic only."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List


@dataclass(frozen=True)
class SyntheticPatientBundle:
    seed: int
    patient_id: str
    bundle: Dict[str, Any]
    synthetic_label: str = "SYNTHETIC — NOT REAL PATIENT DATA"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seed": self.seed,
            "patient_id": self.patient_id,
            "synthetic_label": self.synthetic_label,
            "bundle": self.bundle,
        }


def generate_synthetic_bundle(seed: int = 42) -> SyntheticPatientBundle:
    rng = random.Random(seed)
    patient_id = f"synthetic-{hashlib.sha256(str(seed).encode()).hexdigest()[:12]}"
    birth = date(1970, 1, 1) + timedelta(days=rng.randint(0, 16000))
    gender = rng.choice(["male", "female", "other"])
    family = f"Demo{seed % 97}"
    given = rng.choice(["Alex", "Jordan", "Sam", "Riley"])

    patient: Dict[str, Any] = {
        "resourceType": "Patient",
        "id": patient_id,
        "meta": {"tag": [{"system": "urn:medx:synthetic", "code": "synthetic"}]},
        "name": [{"family": family, "given": [given]}],
        "gender": gender,
        "birthDate": birth.isoformat(),
    }

    encounter_id = f"enc-{patient_id}"
    encounter: Dict[str, Any] = {
        "resourceType": "Encounter",
        "id": encounter_id,
        "status": "finished",
        "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB"},
        "subject": {"reference": f"Patient/{patient_id}"},
        "period": {"start": "2024-01-10", "end": "2024-01-10"},
    }

    obs_id = f"obs-{patient_id}-hba1c"
    observation_hba1c: Dict[str, Any] = {
        "resourceType": "Observation",
        "id": obs_id,
        "status": "final",
        "code": {
            "coding": [
                {
                    "system": "http://loinc.org",
                    "code": "4548-4",
                    "display": "Hemoglobin A1c/Hemoglobin.total in Blood",
                }
            ]
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "valueQuantity": {"value": round(5.4 + rng.random() * 2.0, 1), "unit": "%"},
        "effectiveDateTime": "2024-01-10",
    }

    obs_creat_id = f"obs-{patient_id}-creat"
    observation_creat: Dict[str, Any] = {
        "resourceType": "Observation",
        "id": obs_creat_id,
        "status": "final",
        "code": {
            "coding": [
                {
                    "system": "http://loinc.org",
                    "code": "2160-0",
                    "display": "Creatinine [Mass/volume] in Serum or Plasma",
                }
            ]
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "valueQuantity": {"value": round(0.7 + rng.random() * 0.6, 2), "unit": "mg/dL"},
        "effectiveDateTime": "2024-01-08",
    }

    condition_id = f"cond-{patient_id}"
    condition: Dict[str, Any] = {
        "resourceType": "Condition",
        "id": condition_id,
        "clinicalStatus": {
            "coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]
        },
        "code": {
            "coding": [
                {
                    "system": "http://snomed.info/sct",
                    "code": "44054006",
                    "display": "Type 2 diabetes mellitus",
                }
            ]
        },
        "subject": {"reference": f"Patient/{patient_id}"},
    }

    med_id = f"med-{patient_id}"
    medication_request: Dict[str, Any] = {
        "resourceType": "MedicationRequest",
        "id": med_id,
        "status": "active",
        "intent": "order",
        "medicationCodeableConcept": {
            "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "860975", "display": "Metformin"}]
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "dosageInstruction": [{"text": "500 mg PO twice daily with meals (historical record — not an AI order)"}],
    }

    allergy_id = f"algy-{patient_id}"
    allergy: Dict[str, Any] = {
        "resourceType": "AllergyIntolerance",
        "id": allergy_id,
        "clinicalStatus": {
            "coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "code": "active"}]
        },
        "code": {
            "coding": [{"system": "http://snomed.info/sct", "code": "387207008", "display": "Penicillin"}]
        },
        "patient": {"reference": f"Patient/{patient_id}"},
        "type": "allergy",
    }

    report_id = f"rad-{patient_id}"
    diagnostic_report: Dict[str, Any] = {
        "resourceType": "DiagnosticReport",
        "id": report_id,
        "status": "final",
        "code": {
            "coding": [{"system": "http://loinc.org", "code": "18748-4", "display": "Diagnostic imaging study"}]
        },
        "subject": {"reference": f"Patient/{patient_id}"},
        "effectiveDateTime": "2024-01-05",
        "conclusion": (
            "SYNTHETIC CHEST X-RAY: No acute cardiopulmonary abnormality. "
            "Incidental note of mild degenerative change. Clinician correlation required."
        ),
    }

    entries: List[Dict[str, Any]] = [
        {"resource": patient},
        {"resource": encounter},
        {"resource": observation_hba1c},
        {"resource": observation_creat},
        {"resource": condition},
        {"resource": medication_request},
        {"resource": allergy},
        {"resource": diagnostic_report},
    ]

    bundle: Dict[str, Any] = {
        "resourceType": "Bundle",
        "type": "collection",
        "timestamp": "2024-01-15T12:00:00Z",
        "identifier": {"system": "urn:medx:synthetic", "value": patient_id},
        "entry": entries,
    }

    return SyntheticPatientBundle(seed=seed, patient_id=patient_id, bundle=bundle)