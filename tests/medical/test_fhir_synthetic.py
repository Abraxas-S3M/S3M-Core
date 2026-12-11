"""Synthetic FHIR bundle tests."""

from __future__ import annotations

from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.fhir.validate import validate_bundle_minimum


def test_synthetic_bundle_is_reproducible() -> None:
    a = generate_synthetic_bundle(99)
    b = generate_synthetic_bundle(99)
    assert a.patient_id == b.patient_id
    assert a.bundle == b.bundle


def test_bundle_passes_minimum_validation() -> None:
    bundle = generate_synthetic_bundle(7).bundle
    assert validate_bundle_minimum(bundle) == []


def test_synthetic_tag_present() -> None:
    patient = generate_synthetic_bundle(1).bundle["entry"][0]["resource"]
    tags = patient.get("meta", {}).get("tag") or []
    assert any(t.get("code") == "synthetic" for t in tags)
