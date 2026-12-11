"""MEDX pilot rehearsal — integrated demo06, companion, research, genomics, resilience (Prompts 21–29)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.pilot.rehearsal import MedxPilotRehearsal
from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

HEADERS = {
    FIXTURE_ACTOR_HEADER: "demo-clinician",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture
def pilot_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[PilotStoreLayout, None, None]:
    layout = PilotStoreLayout(tmp_path / "pilot_stores")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    apply_layout(layout)
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    yield layout


@pytest.fixture
def client(pilot_layout: PilotStoreLayout) -> TestClient:
    del pilot_layout
    return TestClient(app)


def test_pilot_full_rehearsal_tracks(pilot_layout: PilotStoreLayout) -> None:
    rehearsal = MedxPilotRehearsal(pilot_layout)
    result = rehearsal.run_full_rehearsal(write_scorecard=False)
    assert result["tracks"]["clinician"]["import_original"] == "committed"
    assert result["tracks"]["clinician"]["obligation_reopened"] is True
    assert result["tracks"]["patient"]["follow_up_status"] == "reviewed"
    assert result["tracks"]["research"]["reproduced_alpha"] is True
    assert result["tracks"]["genetics"]["new_review_required"] is True
    assert result["resilience"]["failed"] == 0
    assert pilot_layout.checkpoint_file.is_file()


def test_pilot_api_reset_and_run(client: TestClient) -> None:
    assert client.post("/api/medx/workflow/pilot/reset", headers=HEADERS).status_code == 200
    run = client.post("/api/medx/workflow/pilot/run", headers=HEADERS)
    assert run.status_code == 200
    body = run.json()
    assert body["tracks"]["clinician"]["finding_id"] == "finding-demo06-pulm-nodule"


def test_duplicate_delivery_idempotent(pilot_layout: PilotStoreLayout) -> None:
    rehearsal = MedxPilotRehearsal(pilot_layout)
    rehearsal.reset_all_stores()
    res = rehearsal.run_resilience()
    dup = next(c for c in res["checks"] if c["check_id"] == "duplicate_delivery")
    assert dup["passed"] is True


def test_scorecard_writes_file(pilot_layout: PilotStoreLayout) -> None:
    from src.medical.pilot.scorecard import ReadinessScorecardBuilder

    rehearsal = MedxPilotRehearsal(pilot_layout).run_full_rehearsal(write_scorecard=False)
    card = ReadinessScorecardBuilder(layout=pilot_layout).build_from_rehearsal(rehearsal, run_pytest=False)
    assert card["git_commit"] != "unknown"
    assert card["clinical_validation_status"]["clinically_validated"] is False
    assert pilot_layout.scorecard_file.is_file()
    on_disk = json.loads(pilot_layout.scorecard_file.read_text(encoding="utf-8"))
    assert on_disk["synthetic_label"] == "SYNTHETIC_MEDX_PILOT_REHEARSAL"
