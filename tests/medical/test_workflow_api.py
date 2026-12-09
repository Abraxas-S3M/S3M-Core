"""MEDX workflow HTTP routes with principal headers."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.pet import service as pet_service
from src.medical.workflow import findings_service as workflow_service


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "api.db"
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(db))
    pet_service.get_profile_store.cache_clear()
    pet_service.get_patient_evidence_service.cache_clear()
    workflow_service.get_findings_workflow_service.cache_clear()
    return TestClient(app)


def _headers(patient_id: str = "patient-1") -> dict[str, str]:
    return {
        "X-Medx-Tenant-Id": "tenant-1",
        "X-Medx-Actor-Id": "clinician-1",
        "X-Medx-Patient-Scope": patient_id,
    }


def test_workflow_seed_list_detail_review(client: TestClient) -> None:
    seed = client.post(
        "/api/medx/workflow/seed-demo",
        json={"patient_id": "patient-1"},
        headers=_headers(),
    )
    assert seed.status_code == 200
    finding_id = seed.json()["finding"]["finding_id"]
    listed = client.get(
        "/api/medx/workflow/findings",
        params={"patient_id": "patient-1"},
        headers=_headers(),
    )
    assert listed.status_code == 200
    assert any(row["finding_id"] == finding_id for row in listed.json())
    detail = client.get(f"/api/medx/workflow/findings/{finding_id}", headers=_headers())
    assert detail.status_code == 200
    body = detail.json()
    assert body["finding_kind"] == "report_derived_candidate"
    assert body["claim"]["verified_observation"] is False
    rev_id = body["revision_id"]
    review = client.post(
        f"/api/medx/workflow/findings/{finding_id}/reviews",
        json={"expected_revision_id": rev_id, "decision": "accepted"},
        headers=_headers(),
    )
    assert review.status_code == 200


def test_revoked_evidence_forbidden(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seed = client.post(
        "/api/medx/workflow/seed-demo",
        json={"patient_id": "patient-1"},
        headers=_headers(),
    )
    ev_id = seed.json()["evidence_revision_id"]
    monkeypatch.setenv("S3M_MEDX_REVOKED_EVIDENCE_IDS", ev_id)
    finding_id = seed.json()["finding"]["finding_id"]
    detail = client.get(f"/api/medx/workflow/findings/{finding_id}", headers=_headers())
    assert detail.status_code == 403