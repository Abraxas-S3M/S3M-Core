"""MX-34 — end-to-end synthetic journeys A–D (slow)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.e2e.journeys import (
    run_all_journeys,
    run_journey_a_returning_service_member,
    run_journey_b_diabetes_pgx,
    run_journey_c_lung_nodule,
    run_journey_d_oncology_board,
)
from src.medical.e2e.release_checks import run_release_safety_checks
from src.medical.e2e.treatment_route_scores import assert_r3_statin_ordering
from src.medical.flags import medx_inference_enabled
from src.medical.telehealth.store import TelehealthStore


@pytest.mark.slow
def test_journey_a_returning_service_member(e2e_env: Path) -> None:
    del e2e_env
    report = run_journey_a_returning_service_member(
        telehealth_store=TelehealthStore(":memory:"),
        follow_up_db=":memory:",
    )
    assert report.passed, report.to_dict()


@pytest.mark.slow
def test_journey_b_diabetes_pgx_r3_ordering(e2e_env: Path) -> None:
    del e2e_env
    assert assert_r3_statin_ordering({"SLCO1B1": "decreased_function"})
    report = run_journey_b_diabetes_pgx()
    assert report.passed, report.to_dict()


@pytest.mark.slow
def test_journey_c_lung_nodule_closure(e2e_env: Path) -> None:
    del e2e_env
    report = run_journey_c_lung_nodule(follow_up_db=":memory:")
    assert report.passed, report.to_dict()


@pytest.mark.slow
def test_journey_d_oncology_board_watch(e2e_env: Path) -> None:
    db = e2e_env / "genomics_workflow.sqlite3"
    report = run_journey_d_oncology_board(workflow_db_path=str(db))
    assert report.passed, report.to_dict()


@pytest.mark.slow
def test_all_journeys_and_release_gates(e2e_env: Path) -> None:
    db = e2e_env / "genomics_all.sqlite3"
    reports = run_all_journeys(workflow_db_path=str(db))
    assert all(r.passed for r in reports), [r.to_dict() for r in reports]
    safety = run_release_safety_checks()
    assert safety.passed, safety.to_dict()
    assert medx_inference_enabled() is False
