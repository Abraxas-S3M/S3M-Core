"""Clinician review of specialist proposals — synthetic demo integration tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import IMAGING_RECORD_ID, STABLE_TASK_ID, reset_demo_database, seed_demo_workflow
from src.medical.workflow.specialist_review_service import STABLE_ROUTE_DECISION_ID


HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture()
def demo_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db = tmp_path / "medx_demo.sqlite3"
    cb = tmp_path / "medx_change_brief.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(cb))
    reset_connection_cache()
    reset_demo_database(db_path=db)
    seed_demo_workflow(db_path=db)
    yield db


@pytest.fixture()
def client(demo_db: Path) -> TestClient:
    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


def _material_amendment(client: TestClient) -> dict:
    return client.post(
        "/api/medx/workflow/demo/controls/material-amendment",
        headers=HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    ).json()


def test_specialist_disagreement_and_clinician_correct_review(client: TestClient) -> None:
    _material_amendment(client)
    view = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    )
    assert view.status_code == 200
    body = view.json()
    assert body["disagreement"] is True
    assert len(body["proposals"]) == 2
    states = {p["comparison_state"] for p in body["proposals"]}
    assert "ready" in states

    cand = body["proposals"][0]
    corrected = (
        "3-month CT follow-up for 8 mm RUL nodule with coordinator ownership; "
        "corrected from specialist wording to match amended SYNTHETIC report."
    )
    review = client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "correct",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": cand["candidate_revision"],
            "expected_evidence_revision_id": body["current_evidence_revision_id"],
            "corrected_summary": corrected,
            "idempotency_key": "demo-review-001",
        },
    )
    assert review.status_code == 200
    rev_body = review.json()
    assert rev_body["resulting_finding_revision_id"]
    assert rev_body["view"]["status"] == "completed"
    assert rev_body["view"]["review_history"]

    dup = client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "correct",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": cand["candidate_revision"],
            "expected_evidence_revision_id": body["current_evidence_revision_id"],
            "corrected_summary": corrected,
            "idempotency_key": "demo-review-001",
        },
    )
    assert dup.status_code == 200
    assert dup.json().get("deduplicated") is True


def test_reconsideration_after_subsequent_amendment(client: TestClient) -> None:
    first = _material_amendment(client)
    view1 = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    ).json()
    cand = view1["proposals"][0]
    client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "accept",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": cand["candidate_revision"],
            "expected_evidence_revision_id": view1["current_evidence_revision_id"],
            "idempotency_key": "accept-1",
        },
    )
    second = _material_amendment(client)
    assert second["material"] is True
    view2 = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    ).json()
    assert view2["status"] == "reconsideration"


def test_stale_evidence_requires_refresh_before_accept(client: TestClient) -> None:
    _material_amendment(client)
    view = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    ).json()
    cand = view["proposals"][0]
    stale = client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "accept",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": cand["candidate_revision"],
            "expected_evidence_revision_id": "rev-does-not-exist",
            "idempotency_key": "stale-1",
        },
    )
    assert stale.status_code == 409
    refresh = client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/refresh-comparison",
        headers=HEADERS,
    )
    assert refresh.status_code == 200
    view2 = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    ).json()
    cand2 = view2["proposals"][0]
    ok = client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "accept",
            "expected_candidate_id": cand2["candidate_id"],
            "expected_candidate_revision": cand2["candidate_revision"],
            "expected_evidence_revision_id": view2["current_evidence_revision_id"],
            "idempotency_key": "stale-accept",
        },
    )
    assert ok.status_code == 200


def test_restricted_evidence_and_concurrent_revision_mismatch(client: TestClient) -> None:
    _material_amendment(client)
    client.post("/api/medx/workflow/demo/controls/revoke-restricted-source", headers=HEADERS)
    view = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    ).json()
    assert any(p["comparison_state"] == "restricted_evidence" for p in view["proposals"])

    cand = view["proposals"][0]
    stale_revision = max(1, cand["candidate_revision"] - 1)
    if stale_revision == cand["candidate_revision"]:
        stale_revision = 1
    conflict = client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "defer",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": stale_revision if stale_revision != cand["candidate_revision"] else 999,
            "expected_evidence_revision_id": view["current_evidence_revision_id"],
            "idempotency_key": "conflict-1",
        },
    )
    assert conflict.status_code == 409


def test_persistence_after_restart(client: TestClient, demo_db: Path) -> None:
    _material_amendment(client)
    timeline1 = client.get("/api/medx/workflow/demo/timeline", headers=HEADERS).json()
    reset_connection_cache()
    import os

    os.environ["S3M_MEDX_DEMO_DB"] = str(demo_db)
    timeline2 = client.get("/api/medx/workflow/demo/timeline", headers=HEADERS).json()
    assert timeline1["patient_id"] == timeline2["patient_id"]
    route = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    )
    assert route.status_code == 200
    assert route.json()["proposals"]


def test_follow_up_obligation_on_review(client: TestClient) -> None:
    _material_amendment(client)
    view = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    ).json()
    cand = view["proposals"][0]
    client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "correct",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": cand["candidate_revision"],
            "expected_evidence_revision_id": view["current_evidence_revision_id"],
            "corrected_summary": "Corrected finding with explicit follow-up.",
            "propose_follow_up": True,
            "follow_up_reason": "Reviewed interval change requires coordinator follow-up.",
            "follow_up_owner_actor_id": "care-team-coordinator",
            "idempotency_key": "fu-1",
        },
    )
    inbox = client.get("/api/medx/workflow/demo/follow-up-inbox", headers=HEADERS).json()
    task = next(t for t in inbox["tasks"] if t["task_id"] == STABLE_TASK_ID)
    assert task["status"] == "open"
    assert "coordinator" in (task.get("reopen_reason") or "").lower() or task.get("owner_actor_id") == "care-team-coordinator"


def test_dismiss_skips_follow_up_propagation(client: TestClient) -> None:
    _material_amendment(client)
    view = client.get(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}",
        headers=HEADERS,
    ).json()
    cand = view["proposals"][0]
    out = client.post(
        f"/api/medx/workflow/demo/route-decisions/{STABLE_ROUTE_DECISION_ID}/review",
        headers=HEADERS,
        json={
            "action": "dismiss",
            "expected_candidate_id": cand["candidate_id"],
            "expected_candidate_revision": cand["candidate_revision"],
            "expected_evidence_revision_id": view["current_evidence_revision_id"],
            "dismiss_reason": "Rejected draft",
            "propose_follow_up": True,
            "follow_up_reason": "Should not propagate",
            "idempotency_key": "fu-dismiss-blocked",
        },
    ).json()
    assert out.get("follow_up") is None
