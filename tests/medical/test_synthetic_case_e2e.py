"""End-to-end demo06 synthetic MEDX case across FHIR intake, PET, workflow, follow-up, and case replay."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.constants import DEMO06_CASE_ID, WORKFLOW_FINDING_ID
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

HEADERS = {
    FIXTURE_ACTOR_HEADER: "care-team-radiologist",
    FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
}


@pytest.fixture
def medx_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    root = tmp_path / "dbs"
    root.mkdir()
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(root / "profile.db"))
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", str(root / "fhir_intake.db"))
    monkeypatch.setenv("S3M_MEDX_FOLLOW_UP_DB", str(root / "follow_up.db"))
    monkeypatch.setenv("S3M_MEDX_CASE_DB", str(root / "case.db"))
    monkeypatch.setenv("MEDX_DB_PATH", str(root / "persistence.db"))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(root / "change_brief.db"))
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    yield root
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]


@pytest.fixture
def client(medx_env: Path) -> TestClient:
    del medx_env
    return TestClient(app)


def test_demo06_full_sequence_via_routes(client: TestClient, medx_env: Path) -> None:
    base = "/api/medx/workflow/synthetic-case/demo06"
    assert client.post(f"{base}/reset", headers=HEADERS).status_code == 200

    original = client.post(f"{base}/import/original", headers=HEADERS)
    assert original.status_code == 200
    assert original.json()["import"]["status"] == "committed"

    finding = client.get(f"{base}/finding", headers=HEADERS)
    assert finding.status_code == 200
    body = finding.json()
    assert body["finding_id"] == WORKFLOW_FINDING_ID
    assert body["edges"]
    cited = body["edges"][0]["cited_excerpt"]
    assert "cardiopulmonary" in (cited or "").lower()
    revision_id = body["revision_id"]

    review = client.post(
        f"{base}/reviews",
        headers=HEADERS,
        params={"expected_revision_id": revision_id},
    )
    assert review.status_code == 200

    closed = client.post(f"{base}/follow-up/close", headers=HEADERS)
    assert closed.status_code == 200
    assert closed.json()["obligation"]["status"] == "closed"

    checkpoint = client.post(f"{base}/checkpoints/pre-amendment", headers=HEADERS)
    assert checkpoint.status_code == 200
    checkpoint_id = checkpoint.json()["checkpoint_id"]

    amended = client.post(f"{base}/import/amended", headers=HEADERS)
    assert amended.status_code == 200
    assert amended.json()["import"]["status"] == "committed"

    inbox = client.get(f"{base}/inbox", headers=HEADERS)
    assert inbox.status_code == 200
    items = inbox.json()["items"]
    assert len(items) == 1
    assert items[0]["status"] == "open"

    brief = client.get(f"{base}/change-brief", headers=HEADERS)
    assert brief.status_code == 200
    brief_body = brief.json()
    assert brief_body.get("groups")

    state = client.get(f"{base}/state", headers=HEADERS)
    assert state.status_code == 200
    unified = state.json()
    assert unified["handoff_pending"] == 0
    assert unified["effective_impact_keys"] >= 1
    assert unified["follow_up_obligation"]["status"] == "open"
    assert unified["fhir_intake_snapshot"]["obligations"][0]["status"] == "reopened"

    history = client.get(f"{base}/history/{checkpoint_id}", headers=HEADERS)
    assert history.status_code == 200
    chart = history.json()["chart"]
    assert chart["task"]["status"] == "closed"
    assert WORKFLOW_FINDING_ID in chart["findings"]

    # Process restart: drop singletons and reopen same SQLite files.
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    for key in (
        "S3M_MEDX_PROFILE_DB",
        "S3M_MEDX_FHIR_INTAKE_DB",
        "S3M_MEDX_FOLLOW_UP_DB",
        "S3M_MEDX_CASE_DB",
        "MEDX_DB_PATH",
        "MEDX_WORKFLOW_DB_PATH",
    ):
        os.environ[key] = str(medx_env / Path(os.environ[key]).name)

    client2 = TestClient(app)
    state2 = client2.get(f"{base}/state", headers=HEADERS)
    assert state2.status_code == 200
    assert state2.json()["follow_up_obligation"]["status"] == "open"

    dup = client2.post(f"{base}/import/amended", headers=HEADERS)
    assert dup.status_code == 200
    assert dup.json()["import"].get("idempotent_replay") is True

    migration = get_synthetic_case_service().migration_verify_legacy_reviews()
    assert migration["reviews_accessible"] is True

    # Interrupted handoff after PET consumer: pending jobs remain observable, retry converges.
    from src.medical.fhir.intake import load_fixture_envelope
    from src.medical.synthetic_case.constants import FIXTURE_ORIGINAL

    svc = get_synthetic_case_service()
    svc.reset_case()
    svc.import_envelope(load_fixture_envelope(str(FIXTURE_ORIGINAL)), process_handoff=False)
    partial = svc.process_pending_handoffs(stop_after="workflow_finding")
    assert partial["completed"] == 1
    assert partial["failed"] == 1
    assert partial["pending"] == 4
    svc._handoff.requeue_failed()
    done = svc.process_pending_handoffs()
    assert done["pending"] == 0


def test_workflow_ingest_fhir_projection_shares_persistence_delivery(client: TestClient, medx_env: Path) -> None:
    base = "/api/medx/workflow/synthetic-case/demo06"
    client.post(f"{base}/reset", headers=HEADERS)
    client.post(f"{base}/import/original", headers=HEADERS)
    from src.medical.persistence.store import get_medx_store

    count = get_medx_store().connection().execute(
        "SELECT COUNT(*) AS c FROM deliveries WHERE tenant_id=?;",
        ("synthetic-tenant-a",),
    ).fetchone()
    assert int(count["c"]) == 1
