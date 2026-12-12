"""Precision route explanations include grounded evidence (MX-51)."""

from __future__ import annotations

from src.medical.precision.models import RouteCandidateSpec, ScoreRoutesRequest
from src.medical.precision.outcome_store import PrecisionOutcomeStore
from src.medical.precision.store import PrecisionScoreStore
from src.medical.precision.treatment_route_service import TreatmentRouteScoreService


def test_precision_explanation_includes_grounded_answer(isolated_precision_dbs) -> None:
    scores_db, _ = isolated_precision_dbs
    svc = TreatmentRouteScoreService(
        score_store=PrecisionScoreStore(str(scores_db)),
        outcome_store=PrecisionOutcomeStore(":memory:"),
    )
    resp = svc.score_routes(
        patient_id="patient-syn-1",
        req=ScoreRoutesRequest(
            phenotypes={"SLCO1B1": "decreased_function"},
            candidates=[
                RouteCandidateSpec(
                    route_id="rosuva",
                    label="Rosuvastatin",
                    domain="pharmaceutical",
                    role="primary",
                    certainty="HIGH",
                    interaction_items=["rosuvastatin"],
                )
            ],
        ),
        consent_tenant_id="synthetic-tenant-a",
    )
    detail = svc.get_explanation("patient-syn-1", resp.ranked[0].score_id)
    assert detail.grounded_answer is not None
    assert detail.basis.sources
