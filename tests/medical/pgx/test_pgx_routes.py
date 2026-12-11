"""HTTP routes for PGx API."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_pgx_routes import router
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from tests.medical.pgx.conftest import PATIENT_REF

_REPO = Path(__file__).resolve().parents[3]
_LAB_OBS = _REPO / "fixtures" / "medical" / "pgx" / "lab_genomics_observation_cyp2c19.json"


def test_pgx_vcf_and_lab_routes(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("S3M_MEDX_PGX_DB", str(tmp_path / "pgx.db"))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    vcf_resp = client.post(
        "/api/medical/pgx/vcf/run",
        json={"patient_ref": PATIENT_REF},
        headers=headers,
    )
    assert vcf_resp.status_code == 200
    lab_resp = client.post(
        "/api/medical/pgx/lab/observation",
        json={"patient_ref": PATIENT_REF, "observation": json.loads(_LAB_OBS.read_text())},
        headers=headers,
    )
    assert lab_resp.status_code == 200
    body = lab_resp.json()
    assert body["review_tasks"]
