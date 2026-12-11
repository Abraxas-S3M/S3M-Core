"""Deterministic synthetic Synthea-style cohort generation for Medplum staging rehearsals.

Military/tactical context: fixed-seed casualty cohorts support repeatable interoperability drills
without real PHI. Generation stays offline; live load is operator-controlled only.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from src.medical.config import load_fhir_backend_config

SYNTHEA_IDENTIFIER_SYSTEM = "urn:medx:synthea:mx24"


@dataclass(frozen=True)
class SyntheaCohortSpec:
    seed: int
    population: int
    patient_id_prefix: str
    output_dir: Path

    @classmethod
    def from_config(cls, cfg: Optional[Mapping[str, Any]] = None) -> "SyntheaCohortSpec":
        doc = dict(cfg or load_fhir_backend_config())
        block = doc.get("medplum_staging") or {}
        cohort = block.get("synthea_cohort") or {}
        repo = Path(__file__).resolve().parents[3]
        rel = str(cohort.get("output_dir") or "data/medical/synthea/mx24_cohort")
        return cls(
            seed=int(cohort.get("seed") or 24024),
            population=int(cohort.get("population") or 200),
            patient_id_prefix=str(cohort.get("patient_id_prefix") or "synthea-mx24"),
            output_dir=(repo / rel).resolve(),
        )


def patient_logical_id(spec: SyntheaCohortSpec, index: int) -> str:
    if index < 0 or index >= spec.population:
        raise ValueError("cohort index out of range")
    return f"{spec.patient_id_prefix}-{index:04d}"


def _build_patient_resources(spec: SyntheaCohortSpec, index: int) -> List[Dict[str, Any]]:
    rng = random.Random(spec.seed + index)
    pid = patient_logical_id(spec, index)
    birth = date(1945, 1, 1) + timedelta(days=rng.randint(0, 25000))
    given = rng.choice(["Alex", "Jordan", "Riley", "Sam", "Casey"])
    family = f"Synth{index:04d}"
    patient: Dict[str, Any] = {
        "resourceType": "Patient",
        "id": pid,
        "meta": {"tag": [{"system": "urn:medx:synthetic", "code": "synthetic"}]},
        "identifier": [
            {
                "system": SYNTHEA_IDENTIFIER_SYSTEM,
                "value": f"{spec.seed}:{index}",
            }
        ],
        "name": [{"family": family, "given": [given]}],
        "gender": rng.choice(["male", "female", "other"]),
        "birthDate": birth.isoformat(),
    }
    obs_hba1c: Dict[str, Any] = {
        "resourceType": "Observation",
        "id": f"{pid}-hba1c",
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
        "subject": {"reference": f"Patient/{pid}"},
        "valueQuantity": {"value": round(5.0 + rng.random() * 3.0, 1), "unit": "%"},
        "effectiveDateTime": "2024-06-01",
    }
    obs_creat: Dict[str, Any] = {
        "resourceType": "Observation",
        "id": f"{pid}-creat",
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
        "subject": {"reference": f"Patient/{pid}"},
        "valueQuantity": {"value": round(0.6 + rng.random() * 0.8, 2), "unit": "mg/dL"},
        "effectiveDateTime": "2024-06-01",
    }
    encounter: Dict[str, Any] = {
        "resourceType": "Encounter",
        "id": f"{pid}-enc",
        "status": "finished",
        "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB"},
        "subject": {"reference": f"Patient/{pid}"},
        "period": {"start": "2024-06-01", "end": "2024-06-01"},
    }
    condition: Dict[str, Any] = {
        "resourceType": "Condition",
        "id": f"{pid}-cond",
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
        "subject": {"reference": f"Patient/{pid}"},
    }
    medication_request: Dict[str, Any] = {
        "resourceType": "MedicationRequest",
        "id": f"{pid}-med",
        "status": "active",
        "intent": "order",
        "medicationCodeableConcept": {
            "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "860975", "display": "Metformin"}]
        },
        "subject": {"reference": f"Patient/{pid}"},
        "dosageInstruction": [{"text": "500 mg PO twice daily (synthetic historical record)"}],
    }
    allergy: Dict[str, Any] = {
        "resourceType": "AllergyIntolerance",
        "id": f"{pid}-algy",
        "clinicalStatus": {
            "coding": [
                {"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "code": "active"}
            ]
        },
        "code": {"coding": [{"system": "http://snomed.info/sct", "code": "387207008", "display": "Penicillin"}]},
        "patient": {"reference": f"Patient/{pid}"},
        "type": "allergy",
    }
    diagnostic_report: Dict[str, Any] = {
        "resourceType": "DiagnosticReport",
        "id": f"{pid}-rad",
        "status": "final",
        "code": {"coding": [{"system": "http://loinc.org", "code": "18748-4", "display": "Diagnostic imaging study"}]},
        "subject": {"reference": f"Patient/{pid}"},
        "effectiveDateTime": "2024-06-01",
        "conclusion": "SYNTHETIC CHEST X-RAY: no acute process. Clinician review required.",
    }
    return [
        patient,
        encounter,
        obs_hba1c,
        obs_creat,
        condition,
        medication_request,
        allergy,
        diagnostic_report,
    ]


def patient_bundle(spec: SyntheaCohortSpec, index: int) -> Dict[str, Any]:
    entries = [{"resource": res} for res in _build_patient_resources(spec, index)]
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "id": hashlib.sha256(f"{spec.seed}:{index}".encode()).hexdigest()[:16],
        "entry": entries,
    }


def write_cohort_artifacts(spec: SyntheaCohortSpec) -> Dict[str, Any]:
    spec.output_dir.mkdir(parents=True, exist_ok=True)
    manifest: List[Dict[str, Any]] = []
    for index in range(spec.population):
        bundle = patient_bundle(spec, index)
        pid = patient_logical_id(spec, index)
        path = spec.output_dir / f"{pid}.json"
        path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
        manifest.append({"patient_id": pid, "path": str(path.relative_to(spec.output_dir.parent.parent))})
    manifest_path = spec.output_dir / "manifest.json"
    doc = {
        "synthetic_only": True,
        "seed": spec.seed,
        "population": spec.population,
        "patients": manifest,
    }
    manifest_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc


def iter_cohort_bundles(spec: SyntheaCohortSpec) -> Iterable[tuple[str, Dict[str, Any]]]:
    for index in range(spec.population):
        pid = patient_logical_id(spec, index)
        yield pid, patient_bundle(spec, index)
