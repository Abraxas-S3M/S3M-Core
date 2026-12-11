"""Patient 360 assembly tests."""

from __future__ import annotations

from src.medical.orchestrator import MedxOrchestrator
from src.medical.patient360 import build_patient_360


def test_patient_360_contains_required_sections() -> None:
    dash = build_patient_360(seed=42)
    assert "SYNTHETIC" in dash["synthetic_label"]
    assert len(dash["laboratory_results"]) >= 2
    assert dash["patient_timeline"]
    assert dash["clinical_evidence"]["human_review_required"] is True
    assert dash["medications"]
    assert dash["allergies"]
    assert dash["radiology_summary"]["conclusion"]
    assert dash["provenance"]["inference_executed"] is False


def test_orchestrator_denies_unknown_role() -> None:
    orch = MedxOrchestrator()
    out = orch.patient_360(seed=1, role="unknown")
    assert out["error"] == "role_denied"
