"""PAS bundle profile validation against engineering fixtures."""

from __future__ import annotations

import json
from pathlib import Path

from src.medical.payer.da_vinci.pas import build_pas_submit_bundle
from src.medical.payer.da_vinci.pas_validate import validate_pas_bundle

_FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "fixtures"
    / "medical"
    / "payer"
    / "pas_submit_bundle_v1.json"
)


def test_fixture_pas_bundle_validates() -> None:
    bundle = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    ok, errors = validate_pas_bundle(bundle)
    assert ok, errors


def test_builder_pas_bundle_validates() -> None:
    bundle = build_pas_submit_bundle(
        patient_ref="Patient/synthetic-verified",
        practitioner_ref="Practitioner/synthetic-requester",
        service_code="synthetic-mri-lumbar",
        service_display="MRI lumbar spine (synthetic indication)",
    )
    ok, errors = validate_pas_bundle(bundle)
    assert ok, errors
    assert bundle["entry"][0]["resource"]["use"] == "preauthorization"
