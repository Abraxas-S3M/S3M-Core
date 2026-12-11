"""Reproducibility manifest completeness for molecular hypothesis runs."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.admission import AdmissionVerdict
from src.medical.pet.principal import MedxPrincipal
from src.medical.research_lab.manifest import validate_manifest_complete
from src.medical.research_lab.models import ExperimentSpec, MolecularModelKind, ReproducibilityManifest
from src.medical.research_lab.service import ResearchLabService
from src.medical.research_lab.store import ResearchLabStore, reset_research_lab_connection_cache


@pytest.fixture
def lab_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "research_lab.sqlite3"
    monkeypatch.setenv("MEDX_RESEARCH_LAB_DB_PATH", str(db))
    reset_research_lab_connection_cache()
    svc = ResearchLabService(store=ResearchLabStore())
    principal = MedxPrincipal(
        tenant_id="tenant-demo",
        actor_id="researcher-1",
        allowed_patient_ids=frozenset({"*"}),
        role="researcher",
    )
    yield svc, principal
    reset_research_lab_connection_cache()


def _admitted(model_id: str) -> AdmissionVerdict:
    return AdmissionVerdict(model_id=model_id, admitted=True, inference_allowed=False, reasons=[])


def test_run_manifest_is_complete(lab_service) -> None:
    svc, principal = lab_service
    spec = ExperimentSpec(
        model_kind=MolecularModelKind.CELLGEMMA,
        dataset_version="synthetic-scrna-2025-12",
        parameters={"perturbation_target": "GENE-0010", "top_k": 10},
    )
    created = svc.create_experiment(principal, spec)
    result = svc.run_experiment(
        principal, experiment_id=created["experiment_id"], admission_check=_admitted
    )
    manifest = result["manifest"]
    errors = validate_manifest_complete(ReproducibilityManifest.model_validate(manifest))
    assert errors == []
    assert manifest["synthetic_non_identifying"] is True
    assert result["output"]["classification"] == "research_molecular_hypothesis"
