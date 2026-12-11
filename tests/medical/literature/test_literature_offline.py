from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_literature_routes import router
from src.medical.literature.knowledge_port import FixtureKnowledgeConnector
from src.medical.literature.models import LiteratureQueryRequest, PersonalHealthSignature
from src.medical.literature.service import LiteratureService
from src.medical.literature.store import LiteratureStore
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from tests.medical.literature.conftest import CLINICIAN, PATIENT


def _phs_statin() -> PersonalHealthSignature:
    return PersonalHealthSignature(
        patient_id=PATIENT,
        conditions=["hyperlipidemia"],
        genotype=["SLCO1B1"],
        medications=["statin"],
        outcome_focus="myopathy",
    )


def _phs_berberine() -> PersonalHealthSignature:
    return PersonalHealthSignature(
        patient_id=PATIENT,
        conditions=["type 2 diabetes"],
        supplements=["berberine"],
        outcome_focus="glycaemia",
    )


def test_statin_slco1b1_fixture_query(
    literature_service: LiteratureService,
    literature_principal,
) -> None:
    literature_service._connector = FixtureKnowledgeConnector("statin_slco1b1")
    resp = literature_service.run_query(
        LiteratureQueryRequest(phs=_phs_statin()),
        principal=literature_principal,
        patient_id=PATIENT,
    )
    assert "PMID:30000001" in resp.retrieval_refs
    assert resp.summaries
    assert resp.summaries[0].certainty in {"high", "moderate", "low", "very_low"}
    assert "PMID:" in resp.answer_text or "DRAFT" in resp.answer_text
    for cite in resp.answer_citations:
        assert cite in resp.retrieval_refs


def test_berberine_glycaemia_fixture_query(
    tmp_path,
    literature_principal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle_db = tmp_path / "lifecycle2.db"
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(lifecycle_db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
    from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service

    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    MedxConsentService().create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id="patient-issuer",
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["care_coordination"],
        purposes=["literature_intelligence"],
    )
    store = LiteratureStore(str(tmp_path / "lit.db"))
    svc = LiteratureService(store=store, connector=FixtureKnowledgeConnector("berberine_glycaemia"))
    resp = svc.run_query(
        LiteratureQueryRequest(phs=_phs_berberine()),
        principal=literature_principal,
        patient_id=PATIENT,
    )
    assert "PMID:31000001" in resp.retrieval_refs
    assert any("berberine" in s.route.lower() or "Berberine" in str(s.route) for s in resp.summaries) or resp.summaries


def test_literature_api_routes(
    tmp_path,
    monkeypatch,
    literature_principal,
) -> None:
    lifecycle_db = tmp_path / "lifecycle_api.db"
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(lifecycle_db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
    from src.medical.access_lifecycle.db import reset_access_lifecycle_cache

    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    MedxConsentService().create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id="patient-issuer",
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["care_coordination"],
        purposes=["literature_intelligence"],
    )
    store = LiteratureStore(str(tmp_path / "api_lit.db"))
    svc = LiteratureService(store=store, connector=FixtureKnowledgeConnector("statin_slco1b1"))
    from src.medical.literature import service as service_mod
    from src.medical.workflow.dependencies import override_workflow_principal

    monkeypatch.setattr(service_mod, "get_literature_service", lambda: svc)

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_medx_workflow_fixture_principal] = override_workflow_principal(
        literature_principal
    )
    client = TestClient(app)

    body = {"phs": _phs_statin().model_dump(), "tenant_id": "tenant-alpha-synthetic"}
    post = client.post("/api/medical/literature/query", json=body)
    assert post.status_code == 200
    data = post.json()
    evidence_id = data["summaries"][0]["evidence_id"]
    got = client.get(f"/api/medical/literature/evidence/{evidence_id}")
    assert got.status_code == 200
    assert got.json()["summary"]["evidence_id"] == evidence_id
