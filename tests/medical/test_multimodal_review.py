"""Multimodal synthetic imaging review panel — access, amendments, and local media."""

from __future__ import annotations

from pathlib import Path
from typing import Generator
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from src.medical.imaging.constants import (
    CHECKPOINT_DEMO_ID,
    DEMO_IMAGING_SOURCE,
    INSTANCE_CURRENT_LOCAL_ID,
    INSTANCE_MISSING_LOCAL_ID,
    INSTANCE_PRIOR_LOCAL_ID,
    REPORT_REVISION_V1_ID,
    STUDY_PRIOR_LOCAL_ID,
    STUDY_WRONG_PATIENT_LOCAL_ID,
)
from src.medical.imaging.store import study_key_for
from src.medical.workflow.db import reset_connection_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import CITED_TEXT, IMAGING_RECORD_ID, reset_demo_database, seed_demo_workflow

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}
REVOKED_HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-revoked-imaging",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture
def demo_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db = tmp_path / "medx_multimodal.sqlite3"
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


def _instance_key(local_id: str) -> str:
    return study_key_for(DEMO_IMAGING_SOURCE, local_id)


def test_multimodal_review_panel_baseline(client: TestClient) -> None:
    resp = client.get("/api/medx/workflow/demo/multimodal-review", headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["inference_enabled"] is False
    assert body["external_viewer_connection"] is False
    assert body["evidence_checkpoint"]["checkpoint_id"] == CHECKPOINT_DEMO_ID
    assert body["report"]["cited_passage"] == CITED_TEXT
    assert len(body["comparison_instances"]["prior"]) >= 1
    assert len(body["comparison_instances"]["current"]) >= 1
    assert body["viewer_connector_reference"]["live_connection"] is False


def test_local_media_serves_fixture_studies(client: TestClient) -> None:
    for local_id in (INSTANCE_PRIOR_LOCAL_ID, INSTANCE_CURRENT_LOCAL_ID):
        key = quote(_instance_key(local_id), safe="")
        resp = client.get(f"/api/medx/workflow/demo/imaging/media/{key}", headers=HEADERS)
        assert resp.status_code == 200
        assert b"SYNTHETIC" in resp.content or b"svg" in resp.content.lower()


def test_wrong_patient_study_binding_denied(client: TestClient) -> None:
    wrong_key = quote(study_key_for(DEMO_IMAGING_SOURCE, STUDY_WRONG_PATIENT_LOCAL_ID), safe="")
    resp = client.get(f"/api/medx/workflow/demo/imaging/access/{wrong_key}", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["access"]["allowed"] is False
    assert resp.json()["access"]["reason_code"] == "patient_binding_unverified"


def test_access_revocation_blocks_media(client: TestClient) -> None:
    key = quote(_instance_key(INSTANCE_PRIOR_LOCAL_ID), safe="")
    resp = client.get(f"/api/medx/workflow/demo/imaging/media/{key}", headers=REVOKED_HEADERS)
    assert resp.status_code == 403


def test_missing_media_reviewable_unavailable(client: TestClient) -> None:
    key = quote(_instance_key(INSTANCE_MISSING_LOCAL_ID), safe="")
    resp = client.get(f"/api/medx/workflow/demo/imaging/media/{key}", headers=HEADERS)
    assert resp.status_code == 404
    payload = resp.json()
    assert payload["reviewable_unavailable"] is True


def test_report_amendment_unchanged_imagery_explanation(client: TestClient) -> None:
    prior = client.get("/api/medx/workflow/demo/multimodal-review", headers=HEADERS).json()
    assert prior["report"]["amendment_explanation"] is None

    amend = client.post(
        "/api/medx/workflow/demo/controls/material-amendment",
        headers=HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    )
    assert amend.status_code == 200
    assert amend.json()["imaging_report_revision"] is not None

    after = client.get("/api/medx/workflow/demo/multimodal-review", headers=HEADERS).json()
    assert after["report"]["amendment_explanation"]
    assert "unchanged" in after["report"]["amendment_explanation"].lower()
    assert len(after["report"]["revisions"]) >= 2
    prior_study = after["comparison_instances"]["prior"][0]
    current_study = after["comparison_instances"]["current"][0]
    assert prior_study["viewer_state"]["available"] is True
    assert current_study["viewer_state"]["available"] is True


def test_corrected_annotation_history_preserved(client: TestClient) -> None:
    body = client.get("/api/medx/workflow/demo/multimodal-review", headers=HEADERS).json()
    anns = body["comparison_instances"]["prior"][0]["annotations"]
    assert len(anns) == 2
    v1 = next(a for a in anns if a["version"] == 1)
    assert v1["superseded_by"]
    pin = body["review_version_pin"]
    assert pin["annotation_version"] == 1
    assert pin["report_revision_id"] == REPORT_REVISION_V1_ID


def test_historical_replay_amendment_idempotent(client: TestClient) -> None:
    client.post(
        "/api/medx/workflow/demo/controls/material-amendment",
        headers=HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    )
    replay = client.post(
        "/api/medx/workflow/demo/controls/replay-amendment",
        headers=HEADERS,
        json={"record_id": IMAGING_RECORD_ID},
    )
    assert replay.status_code == 200
    revisions = client.get("/api/medx/workflow/demo/multimodal-review", headers=HEADERS).json()["report"]["revisions"]
    assert len(revisions) >= 2


def test_browser_surface_includes_multimodal_tab_and_cited_passage(client: TestClient) -> None:
    """Static demo shell exposes multimodal review and cited passage hook for UI tests."""
    html = client.get("/medx-demo/").text
    assert "Multimodal Review" in html
    assert "multimodal-review-content" in html
    js = client.get("/medx-demo/app.js").text
    assert "cited-passage" in js
    assert "/multimodal-review" in js

    panel = client.get("/api/medx/workflow/demo/multimodal-review", headers=HEADERS).json()
    prior_key = quote(_instance_key(INSTANCE_PRIOR_LOCAL_ID), safe="")
    current_key = quote(_instance_key(INSTANCE_CURRENT_LOCAL_ID), safe="")
    assert panel["report"]["cited_passage"] == CITED_TEXT
    assert client.get(f"/api/medx/workflow/demo/imaging/media/{prior_key}", headers=HEADERS).status_code == 200
    assert client.get(f"/api/medx/workflow/demo/imaging/media/{current_key}", headers=HEADERS).status_code == 200


def test_imaging_catalog_contracts() -> None:
    from src.medical.integrations.catalog import imaging_integration_contracts

    contracts = imaging_integration_contracts()
    assert contracts["ohif"]["auto_execute"] is False
    assert contracts["monai"]["category"] == "imaging_analysis"
