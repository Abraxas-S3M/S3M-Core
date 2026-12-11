"""End-to-end PGx service: VCF → lab merge → MX-16 phenotypes → FHIR export."""

from __future__ import annotations

import json
from pathlib import Path

from src.medical.precision.interaction_graph import screen
from fixtures.medical.interactions.r2_knowledge_fixture import R2_KNOWLEDGE
from src.medical.pgx.service import PgxService
from src.medical.workflow.principal import principal_from_mapping
from tests.medical.pgx.conftest import CLINICIAN, PATIENT_REF

_REPO = Path(__file__).resolve().parents[3]
_LAB_OBS = _REPO / "fixtures" / "medical" / "pgx" / "lab_genomics_observation_cyp2c19.json"


def _principal():
    return principal_from_mapping(
        CLINICIAN,
        {
            "tenant_id": "synthetic-tenant-a",
            "capabilities": ["medx:read"],
        },
        auth_source="test",
    )


def test_vcf_then_lab_feeds_interaction_screen_and_fhir(pgx_service: PgxService) -> None:
    principal = _principal()
    pgx_service.run_from_vcf(principal=principal, patient_ref=PATIENT_REF, use_recorded_pharmcat=True)
    lab_obs = json.loads(_LAB_OBS.read_text(encoding="utf-8"))
    profile = pgx_service.ingest_lab_observation(
        principal=principal,
        patient_ref=PATIENT_REF,
        observation=lab_obs,
    )
    assert profile.review_tasks
    pheno_map = pgx_service.interaction_phenotypes(PATIENT_REF)
    assert pheno_map["CYP2C19"] == "normal_metabolizer"

    bundle = pgx_service.export_fhir_bundle(patient_ref=PATIENT_REF, drugs=["clopidogrel"])
    assert bundle["resourceType"] == "Bundle"
    report_entries = [e for e in bundle["entry"] if e["resource"]["resourceType"] == "DiagnosticReport"]
    assert report_entries

    rep = screen(
        ["simvastatin"],
        pheno_map,
        R2_KNOWLEDGE,
        source_id="test_fixture",
        source_version="r2",
        evidence_pointer="fixture",
    )
    assert any(f.mechanism.startswith("pgx:") for f in rep.findings)

    rec = pgx_service.recommend(
        principal=principal,
        patient_ref=PATIENT_REF,
        gene="SLCO1B1",
        phenotype="decreased_function",
        drug="simvastatin",
    )
    assert rec.guideline_version.startswith("CPIC-2014")
