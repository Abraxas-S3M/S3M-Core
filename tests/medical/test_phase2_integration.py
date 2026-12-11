"""Phase 2 MEDX integration tests — synthetic data only; no upstream execution."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.admission import evaluate_model_admission
from src.medical.audit import audit_report
from src.medical.fhir.backend import get_primary_fhir_backend
from src.medical.integrations.catalog import get_integration_registry, integration_snapshot
from src.medical.orchestrator import MedxOrchestrator
from src.medical.patient360 import build_patient_360

client = TestClient(app)


def test_upstream_audit_catalog_covers_twelve_repos() -> None:
    report = audit_report()
    assert report["audit_count"] == 12
    assert report["commits_verified"] == 12
    assert report["upstream_execution"] is False


def test_primary_fhir_backend_is_medplum_synthetic() -> None:
    backend = get_primary_fhir_backend()
    desc = backend.descriptor()
    assert desc.backend_id == "medplum"
    assert desc.live_connection is False
    bundle = backend.read_synthetic_bundle(seed=7)
    assert "synthetic" in bundle.patient_id


def test_integration_registry_includes_experimental_molecular() -> None:
    registry = get_integration_registry()
    ids = {i.contract().integration_id for i in registry}
    assert "ohif" in ids
    assert "monai" in ids
    assert "scgpt" in ids
    assert "boltz" in ids
    snap = integration_snapshot(patient_id="synthetic-test")
    assert snap["auto_execute_any"] is False
    assert snap["integrations"]["scgpt"]["experimental"] is True


def test_patient_360_phase2_sections() -> None:
    dash = build_patient_360(seed=42)
    assert dash["patient_timeline"]
    assert len(dash["laboratory_results"]) >= 2
    assert dash["radiology_reports"]
    assert dash["clinical_evidence"]["synthetic_only"] is True
    assert dash["fhir_backend"]["primary"]["backend_id"] == "medplum"
    assert dash["integration_snapshot"]["integrations"]["civic_v2"]


def test_model_admission_blocks_inference_by_default() -> None:
    verdict = evaluate_model_admission("medgemma_2_e4b")
    assert verdict.inference_allowed is False
    assert verdict.reasons


def test_orchestrator_phase2_endpoints_via_api() -> None:
    for path in ("/api/medx/audits", "/api/medx/integrations", "/api/medx/admission", "/api/medx/fhir/backend"):
        resp = client.get(path)
        assert resp.status_code == 200, path

    orch = MedxOrchestrator()
    p360 = orch.patient_360(seed=3, role="clinician")
    assert p360["ai_insights"]["human_review_required"] is True
