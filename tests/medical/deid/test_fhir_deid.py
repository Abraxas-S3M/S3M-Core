"""FHIR bundle Safe Harbor de-identification."""

from __future__ import annotations

from src.medical.deid.fhir import anonymize_fhir_bundle
from src.medical.fhir.synthetic import generate_synthetic_bundle


def test_fhir_bundle_redacts_patient_identifiers() -> None:
    generated = generate_synthetic_bundle(42)
    bundle = generated.bundle
    patient = bundle["entry"][0]["resource"]
    assert patient.get("name")
    out = anonymize_fhir_bundle(bundle)
    out_patient = out["entry"][0]["resource"]
    assert "name" not in out_patient or not out_patient.get("name")
