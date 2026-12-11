"""Service-layer tests for treatment route scoring and N-of-1 loop."""

from __future__ import annotations

from src.medical.precision.models import OutcomeUpdateRequest, RouteCandidateSpec, ScoreRoutesRequest
from src.medical.precision.treatment_route_service import TreatmentRouteScoreService
from src.medical.precision.outcome_store import PrecisionOutcomeStore
from src.medical.precision.store import PrecisionScoreStore


def _diabetes_request() -> ScoreRoutesRequest:
    return ScoreRoutesRequest(
        phenotypes={"SLCO1B1": "decreased_function"},
        candidates=[
            RouteCandidateSpec(
                route_id="rosuva",
                label="Rosuvastatin",
                domain="pharmaceutical",
                role="primary",
                certainty="HIGH",
                interaction_items=["rosuvastatin"],
                expected_benefit=0.75,
            ),
            RouteCandidateSpec(
                route_id="simva",
                label="Simvastatin",
                domain="pharmaceutical",
                role="primary",
                certainty="HIGH",
                interaction_items=["simvastatin"],
                personal_fit_override=0.5,
                expected_benefit=0.75,
            ),
            RouteCandidateSpec(
                route_id="ryr",
                label="Red yeast rice + statin",
                domain="nutraceutical",
                role="adjunct",
                certainty="LOW",
                interaction_items=["red_yeast_rice", "rosuvastatin"],
                product_quality_verified=True,
            ),
        ],
    )


def test_weights_version_recorded_on_scores(isolated_precision_dbs) -> None:
    scores_db, _ = isolated_precision_dbs
    svc = TreatmentRouteScoreService(
        score_store=PrecisionScoreStore(str(scores_db)),
        outcome_store=PrecisionOutcomeStore(":memory:"),
    )
    resp = svc.score_routes(
        patient_id="patient-syn-1",
        req=_diabetes_request(),
        consent_tenant_id="synthetic-tenant-a",
    )
    assert resp.ranked
    for row in resp.ranked:
        assert row.weights_version == "2025-12-01.v1"
        assert len(row.inputs_hash) == 16
    by_id = {r.route_id: r for r in resp.ranked}
    assert by_id["ryr"].status == "DO_NOT_USE" and by_id["ryr"].score is None


def test_outcome_update_changes_personal_fit_deterministically(isolated_precision_dbs) -> None:
    _, outcomes_db = isolated_precision_dbs
    svc = TreatmentRouteScoreService(
        score_store=PrecisionScoreStore(":memory:"),
        outcome_store=PrecisionOutcomeStore(str(outcomes_db)),
    )
    before = svc.personal_fit_for_route("patient-syn-1", "metformin_route")
    assert before == 0.7
    upd = OutcomeUpdateRequest(
        route_id="metformin_route",
        prior_mean=-5,
        before=[150, 148, 152],
        after=[138, 137, 140],
    )
    svc.update_outcome(
        patient_id="patient-syn-1",
        req=upd,
        consent_tenant_id="synthetic-tenant-a",
    )
    after = svc.personal_fit_for_route("patient-syn-1", "metformin_route")
    assert after > 0.9
    assert svc.personal_fit_for_route("patient-syn-1", "metformin_route") == after


def test_genotype_guided_score_beats_simvastatin_after_scoring(isolated_precision_dbs) -> None:
    scores_db, _ = isolated_precision_dbs
    svc = TreatmentRouteScoreService(
        score_store=PrecisionScoreStore(str(scores_db)),
        outcome_store=PrecisionOutcomeStore(":memory:"),
    )
    resp = svc.score_routes(
        patient_id="patient-syn-1",
        req=_diabetes_request(),
        consent_tenant_id="synthetic-tenant-a",
    )
    by_id = {r.route_id: r for r in resp.ranked if r.status == "scored"}
    assert by_id["rosuva"].score > by_id["simva"].score
