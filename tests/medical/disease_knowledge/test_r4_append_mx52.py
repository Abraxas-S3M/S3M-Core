from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.medical.disease_knowledge.service import DiseaseKnowledgeService, reset_disease_knowledge_service
from src.medical.precision.diagnostic_service import PersonalizedDiagnosticService
from src.medical.precision.models import SourceFactRef


@pytest.fixture(autouse=True)
def _reset_dk() -> None:
    reset_disease_knowledge_service()


def test_r4_unchanged_without_rare_flag(precision_consent, tmp_path: Path) -> None:
    reset_disease_knowledge_service()
    svc = PersonalizedDiagnosticService()
    profile = svc.build_profile(
        principal=_principal(),
        patient_id="patient-synthetic",
        table_id="synthetic_respiratory_v1",
        findings={"fever": True, "crackles": True},
        finding_provenance={"fever": _fact("f1"), "crackles": _fact("f2")},
    )
    assert profile.rare_disease_considerations == []
    dx_ids = [r.dx_id for r in profile.numeric.differential if r.dx_id != "other_or_not_listed"]
    assert "rare:MONDO:0007947" not in dx_ids


def test_rare_candidates_append_with_basis(precision_consent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.medical.disease_knowledge.build_store import build_from_slice
    from src.medical.disease_knowledge.store import DiseaseKnowledgeStore

    dk_store = build_from_slice(store=DiseaseKnowledgeStore(tmp_path / "dk.db"))
    monkeypatch.setattr(
        "src.medical.disease_knowledge.service.get_disease_knowledge_service",
        lambda: DiseaseKnowledgeService(dk_store),
    )
    svc = PersonalizedDiagnosticService()
    profile = svc.build_profile(
        principal=_principal(),
        patient_id="patient-synthetic",
        table_id="synthetic_respiratory_v1",
        findings={"fever": True},
        finding_provenance={"fever": _fact("f1")},
        symptom_texts=["long fingers", "heart valve leak"],
        include_rare_disease_candidates=True,
    )
    assert profile.rare_disease_considerations
    top = profile.rare_disease_considerations[0]
    assert top.disease_id == "MONDO:0007947"
    assert top.matched_phenotypes
    rare_rows = [r for r in profile.numeric.differential if r.dx_id.startswith("rare:")]
    assert rare_rows
    assert rare_rows[0].source == "phenotype_similarity"
    assert math.isclose(sum(r.probability for r in profile.numeric.differential), 1.0, rel_tol=1e-9)


def _fact(fid: str) -> list[SourceFactRef]:
    return [SourceFactRef(fact_id=fid, domain="synthetic", resource_type="Observation")]


def _principal():
    from src.medical.workflow.capabilities import MedxCapability
    from src.medical.workflow.principal import principal_from_mapping

    return principal_from_mapping(
        "care-team-test",
        {
            "tenant_id": "synthetic-tenant-a",
            "capabilities": [MedxCapability.READ.value],
            "patient_grants": ["*"],
            "source_grants": ["*"],
        },
        auth_source="test",
    )
