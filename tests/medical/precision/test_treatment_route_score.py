import pytest

from src.medical.precision.evidence_certainty import Certainty
from fixtures.medical.interactions.r2_knowledge_fixture import R2_KNOWLEDGE
from src.medical.precision.interaction_graph import screen as _screen
from src.medical.precision.treatment_route_score import RouteInput, rank, score_route


def screen(items, phenotypes=None):
    return _screen(items, phenotypes, knowledge=R2_KNOWLEDGE, source_id="test_fixture",
                   source_version="r2", evidence_pointer="fixture")


def _example_routes():
    ph = {"SLCO1B1": "decreased_function"}
    return [
        RouteInput("first_line", "Guideline first-line therapy", "pharmaceutical", "primary", Certainty.HIGH,
                   interactions=screen(["metformin"], ph), personal_fit=0.9, expected_benefit=0.8, feasibility=0.85),
        RouteInput("nutrition", "Nutrition + activity program", "nutrition", "foundation", Certainty.HIGH,
                   personal_fit=0.85, expected_benefit=0.7, feasibility=0.75),
        RouteInput("rosuva", "Statin chosen for genotype", "pharmaceutical", "primary", Certainty.HIGH,
                   interactions=screen(["rosuvastatin"], ph), personal_fit=0.85, expected_benefit=0.75, feasibility=0.85),
        RouteInput("simva", "Simvastatin standard dose", "pharmaceutical", "primary", Certainty.HIGH,
                   interactions=screen(["simvastatin"], ph), personal_fit=0.5, expected_benefit=0.75, feasibility=0.85),
        RouteInput("berberine", "Berberine adjunct", "nutraceutical", "adjunct", Certainty.LOW,
                   interactions=screen(["berberine", "metformin"], ph), personal_fit=0.6, expected_benefit=0.4, feasibility=0.7,
                   product_quality_verified=True),
        RouteInput("cinnamon", "Cinnamon supplement", "nutraceutical", "adjunct", Certainty.VERY_LOW,
                   personal_fit=0.6, expected_benefit=0.2, feasibility=0.9, product_quality_verified=True),
        RouteInput("ayur", "Untested Ayurvedic batch", "ayurvedic", "adjunct", Certainty.VERY_LOW,
                   traditional_use_only=True, product_quality_verified=False),
        RouteInput("ryr", "Red yeast rice + statin", "nutraceutical", "adjunct", Certainty.LOW,
                   interactions=screen(["red_yeast_rice", "rosuvastatin"], ph), product_quality_verified=True),
    ]


def test_gates_override_scores():
    by = {s.route_id: s for s in rank(_example_routes())}
    assert by["ryr"].status == "DO_NOT_USE" and by["ryr"].score is None
    assert by["ayur"].status == "HOLD" and by["ayur"].score is None


def test_evidence_ceiling_caps_low_certainty_routes():
    by = {s.route_id: s for s in rank(_example_routes())}
    assert by["cinnamon"].score <= 40 and by["berberine"].score <= 60
    # high personal fit can never lift a very-low-certainty route above the ceiling
    r = RouteInput("x", "x", "botanical", "adjunct", Certainty.VERY_LOW, personal_fit=1, expected_benefit=1, feasibility=1)
    s = score_route(r)
    assert s.score == 40 and s.capped


def test_genotype_guided_statin_outranks_simvastatin():
    by = {s.route_id: s for s in rank(_example_routes())}
    assert by["rosuva"].score > by["simva"].score


def test_ranking_order_scored_then_hold_then_do_not_use():
    statuses = [s.status for s in rank(_example_routes())]
    assert statuses == sorted(statuses, key=["scored", "HOLD", "DO_NOT_USE"].index)
    top = rank(_example_routes())[0]
    assert top.route_id in {"first_line", "nutrition", "rosuva"}


def test_geometric_mean_penalises_one_weak_dimension():
    balanced = score_route(RouteInput("a", "a", "pharmaceutical", "primary", Certainty.HIGH, personal_fit=0.7, expected_benefit=0.7, feasibility=0.7))
    lopsided = score_route(RouteInput("b", "b", "pharmaceutical", "primary", Certainty.HIGH, personal_fit=1.0, expected_benefit=1.0, feasibility=0.05))
    assert lopsided.score < balanced.score


def test_ci_widens_with_missing_data_and_stays_within_ceiling():
    full = score_route(RouteInput("a", "a", "nutrition", "foundation", Certainty.MODERATE, data_completeness=1, evidence_consistency=1))
    sparse = score_route(RouteInput("b", "b", "nutrition", "foundation", Certainty.MODERATE, data_completeness=0.3, evidence_consistency=0.4))
    assert (sparse.ci[1] - sparse.ci[0]) > (full.ci[1] - full.ci[0])
    assert sparse.ci[1] <= sparse.ceiling


def test_weights_must_sum_to_one_and_roles_validated():
    with pytest.raises(ValueError):
        score_route(RouteInput("a", "a", "nutrition", "foundation", Certainty.HIGH), {"evidence": 1, "safety": 1, "fit": 0, "benefit": 0, "feasibility": 0})
    with pytest.raises(ValueError):
        score_route(RouteInput("a", "a", "nutrition", "best", Certainty.HIGH))


def test_research_only_never_scored():
    s = score_route(RouteInput("c", "CellGemma hypothesis", "research", "research_only", Certainty.VERY_LOW))
    assert s.status == "HOLD" and s.score is None
