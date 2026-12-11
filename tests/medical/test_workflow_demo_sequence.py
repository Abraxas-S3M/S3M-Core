"""End-to-end synthetic MEDX demo workflow sequence over HTTP."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import (
    FOLLOWUP_RECORD_ID,
    IMAGING_RECORD_ID,
    STABLE_TASK_ID,
    reset_demo_database,
    seed_demo_workflow,
)

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture
def demo_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db = tmp_path / "medx_demo.sqlite3"
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    reset_connection_cache()
    reset_demo_database(db_path=db)
    seed_demo_workflow(db_path=db)
    yield db


@pytest.fixture
def client(demo_db: Path) -> TestClient:
    from src.medical.workflow.demo_app import create_medx_demo_app

    return TestClient(create_medx_demo_app())


def test_full_demo_sequence(client: TestClient) -> None:
    inbox = client.get("/api/medx/workflow/demo/follow-up-inbox", headers=HEADERS)
    assert inbox.status_code == 200
    task = inbox.json()["tasks"][0]
    assert task["task_id"] == STABLE_TASK_ID
    assert task["status"] == "closed"

    timeline = client.get("/api/medx/workflow/demo/timeline", headers=HEADERS)
    assert timeline.status_code == 200
    assert len(timeline.json()["records"]) >= 2

    unrelated = client.post(
        "/api/medx/workflow/demo/controls/unrelated-edit",
        headers=HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    )
    assert unrelated.status_code == 200
    assert unrelated.json()["task_stayed_closed"] is True
    assert unrelated.json()["material"] is False

    inbox2 = client.get("/api/medx/workflow/demo/follow-up-inbox", headers=HEADERS)
    assert inbox2.json()["tasks"][0]["status"] == "closed"

    material = client.post(
        "/api/medx/workflow/demo/controls/material-amendment",
        headers=HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    )
    assert material.status_code == 200
    body = material.json()
    assert body["material"] is True
    assert body["task_id"] == STABLE_TASK_ID
    assert body["task_reopened"] is True

    brief = client.get("/api/medx/workflow/demo/change-brief", headers=HEADERS)
    assert brief.status_code == 200
    assert "3 months" in (brief.json().get("amended_passage") or "")

    ack = client.post(
        f"/api/medx/workflow/demo/tasks/{STABLE_TASK_ID}/acknowledge",
        headers=HEADERS,
    )
    assert ack.status_code == 200
    inbox3 = client.get("/api/medx/workflow/demo/follow-up-inbox", headers=HEADERS)
    assert inbox3.json()["tasks"][0]["status"] == "open"
    assert inbox3.json()["tasks"][0]["acknowledged_at"]

    replay = client.post(
        "/api/medx/workflow/demo/controls/replay-amendment",
        headers=HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    )
    assert replay.status_code == 200
    assert replay.json()["replay"] is True
    assert replay.json()["effective_impact_count"] == 1
    assert replay.json()["open_task_count"] == 1

    transfer = client.post(
        f"/api/medx/workflow/demo/tasks/{STABLE_TASK_ID}/transfer",
        headers=HEADERS,
        json={"new_owner_actor_id": "care-team-coordinator"},
    )
    assert transfer.status_code == 200

    close = client.post(
        f"/api/medx/workflow/demo/tasks/{STABLE_TASK_ID}/close",
        headers=HEADERS,
        json={
            "closing_record_id": FOLLOWUP_RECORD_ID,
            "review_notes": "Synthetic demo closure.",
        },
    )
    assert close.status_code == 200
    assert close.json()["status"] == "closed"


def test_persistence_after_connection_reset(client: TestClient, demo_db: Path) -> None:
    timeline1 = client.get("/api/medx/workflow/demo/timeline", headers=HEADERS).json()
    reset_connection_cache()
    os.environ["S3M_MEDX_DEMO_DB"] = str(demo_db)
    timeline2 = client.get("/api/medx/workflow/demo/timeline", headers=HEADERS).json()
    assert timeline1["patient_id"] == timeline2["patient_id"]
    assert len(timeline2["records"]) == len(timeline1["records"])
