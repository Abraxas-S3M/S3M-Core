"""MX-19 acceptance — unified integrative evidence scale (synthetic fixtures)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_integrative_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.integrative.models import EvaluateInterventionRequest
from src.medical.integrative.quality import ProductQuality, VerificationScheme
from src.medical.integrative.registry import Domain, Intervention
from src.medical.integrative.score import assess_intervention
from src.medical.integrative.service import IntegrativeService
from src.medical.integrative.sources import FakeKnowledgeSearch, IntegrativeSourceAggregator
from src.medical.integrative.traditional import TraditionalUseRecord
from src.medical.literature.models import EvidenceSummary
from src.medical.precision.evidence_certainty import Certainty, EvidenceBody, grade


def test_unverified_manufactured_product_holds(
    integrative_service: IntegrativeService,
    integrative_principal,
) -> None:
    resp = integrative_service.evaluate(
        EvaluateInterventionRequest(
            intervention_id="int-ashwagandha-unverified",
            product_quality=ProductQuality(third_party_verified=False, coa_present=False),
            gather_sources=False,
        ),
        principal=integrative_principal,
        patient_ref="synthetic-demo",
    )
    assert resp.assessment.quality_screen == "hold"
    assert resp.assessment.overall_recommendation == "hold"


def test_verified_product_passes_quality_gate(
    integrative_service: IntegrativeService,
    integrative_principal,
) -> None:
    resp = integrative_service.evaluate(
        EvaluateInterventionRequest(
            intervention_id="int-berberine-verified",
            product_quality=ProductQuality(
                third_party_verified=True,
                verification_scheme=VerificationScheme.USP,
                coa_present=True,
                heavy_metals_tested=True,
            ),
            gather_sources=False,
        ),
        principal=integrative_principal,
        patient_ref="synthetic-demo",
    )
    assert resp.assessment.quality_screen == "pass"


def test_traditional_use_never_raises_r1_certainty() -> None:
    r = grade(EvidenceBody("case_series", traditional_use_documented=True))
    assert r.certainty == Certainty.VERY_LOW
    trad = [
        TraditionalUseRecord(
            record_id="trad-test",
            intervention_id="x",
            domain=Domain.AYURVEDIC,
            label="traditional use",
            narrative="Historical use only",
            source_citation="stub",
        )
    ]
    intervention = Intervention(
        id="x",
        domain=Domain.AYURVEDIC,
        name="Test herb",
        evidence_summaries=[
            EvidenceSummary(
                evidence_id="ev1",
                route="test",
                outcome="outcome",
                population="synthetic",
                certainty="very_low",
                reasons=[],
                pmids=[],
                retrieved_at="2020-01-01T00:00:00+00:00",
            )
        ],
    )
    assessment = assess_intervention(intervention, traditional_records=trad)
    assert assessment.evidence_grade == "very_low"
    assert assessment.traditional_use[0]["heading"] == "traditional use"


def test_every_seed_intervention_has_grade_safety_and_sources(
    integrative_service: IntegrativeService,
    integrative_principal,
) -> None:
    for iid in integrative_service.list_interventions().intervention_ids:
        result = integrative_service.evaluate(
            EvaluateInterventionRequest(intervention_id=iid, gather_sources=True),
            principal=integrative_principal,
            patient_ref="synthetic-demo",
        )
        a = result.assessment
        assert a.evidence_grade
        assert a.safety_screen.status in {"screened", "incomplete"}
        assert a.source_refs
        assert "DRAFT" in result.draft_notice


def test_evaluate_api_returns_route_input_preview(integrative_service: IntegrativeService) -> None:
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.post(
        "/api/medical/integrative/evaluate",
        json={"intervention_id": "int-mediterranean-diet", "gather_sources": False},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["route_input_preview"]["routes"][0]["intervention_id"] == "int-mediterranean-diet"


def test_sources_use_knowledge_port_without_network() -> None:
    fake = FakeKnowledgeSearch()
    agg = IntegrativeSourceAggregator(fake)
    bundle = agg.gather(name="berberine", ingredients=["berberine"])
    assert bundle.pubmed_refs
    assert fake.calls
    assert bundle.licensed_integrative_refs == ["licensed_integrative:vendor_tbd_stub"]
