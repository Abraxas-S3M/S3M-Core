"""MX-53 worklist API contract (FE-11)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_scheduling_routes import scheduling_router
from src.medical.identity.dependencies import get_medx_principal_strict
from src.medical.scheduling.worklist_seed import DEMO_WORKLIST_DAY, seed_worklist_demo_day
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import override_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

WORKLIST_SCHEMA = {
    "type": "object",
    "required": ["date", "clinician", "synthetic", "items", "counts"],
    "properties": {
        "date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "synthetic": {"const": True},
        "clinician": {
            "type": "object",
            "required": ["id", "display_name", "specialty"],
            "properties": {
                "id": {"type": "string"},
                "display_name": {"type": "string"},
                "specialty": {"type": "string"},
            },
        },
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "appointment_id",
                    "start",
                    "patient",
                    "reason",
                    "channel",
                    "status",
                    "flags",
                ],
                "properties": {
                    "channel": {"enum": ["clinic", "telehealth"]},
                    "status": {
                        "enum": [
                            "scheduled",
                            "checked_in",
                            "in_room",
                            "telehealth_waiting",
                            "completed",
                            "cancelled",
                        ]
                    },
                    "flags": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["kind", "label", "severity"],
                            "properties": {
                                "kind": {
                                    "enum": [
                                        "critical_result",
                                        "abnormal_result",
                                        "interaction",
                                        "draft_ready",
                                        "pregnancy",
                                        "precision",
                                    ]
                                },
                                "severity": {"enum": ["critical", "warning", "info"]},
                            },
                        },
                    },
                },
            },
        },
        "counts": {
            "type": "object",
            "required": ["total", "telehealth", "drafts_pending", "critical_results"],
        },
    },
}


@pytest.fixture()
def worklist_client(
    scheduling_service,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> TestClient:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(tmp_path / "pet.db"))
    monkeypatch.setattr("src.medical.flags.medx_api_enabled", lambda: True)
    from src.medical.pet.service import get_patient_evidence_service
    from src.medical.workflow.findings_service import get_findings_workflow_service

    get_patient_evidence_service.cache_clear()
    get_findings_workflow_service.cache_clear()
    seed_worklist_demo_day(scheduling_service)

    principal = MedxWorkflowPrincipal(
        actor_id="practitioner-riyadh-1",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset(
            {
                MedxCapability.READ,
                MedxCapability.REVIEW,
                MedxCapability.SCHEDULING_ADMIN,
            }
        ),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"medplum"}),
        auth_source="test",
    )
    mini = FastAPI()
    mini.include_router(scheduling_router, prefix="/api/medx")
    mini.dependency_overrides[get_medx_principal_strict] = override_workflow_principal(principal)
    return TestClient(mini)


def test_worklist_contract_and_seed_counts(worklist_client: TestClient) -> None:
    resp = worklist_client.get(
        "/api/medx/scheduling/worklist",
        params={"date": DEMO_WORKLIST_DAY.isoformat()},
    )
    assert resp.status_code == 200
    body = resp.json()
    jsonschema.validate(body, WORKLIST_SCHEMA)
    assert body["date"] == "2026-12-13"
    assert body["counts"]["total"] == 14
    assert body["counts"]["telehealth"] >= 4
    assert body["counts"]["critical_results"] >= 2
    assert any(
        item["patient"]["mrn"] == "MRN 0048213" and item["reason"] == "Diabetes follow-up"
        for item in body["items"]
    )


def test_worklist_filters_clinician_and_denies_other_without_admin(worklist_client: TestClient) -> None:
    ok = worklist_client.get(
        "/api/medx/scheduling/worklist",
        params={"date": DEMO_WORKLIST_DAY.isoformat(), "clinician_id": "practitioner-riyadh-1"},
    )
    assert ok.status_code == 200

    clinician = MedxWorkflowPrincipal(
        actor_id="practitioner-riyadh-1",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset(),
        auth_source="test",
    )
    worklist_client.app.dependency_overrides[get_medx_principal_strict] = override_workflow_principal(
        clinician
    )
    denied = worklist_client.get(
        "/api/medx/scheduling/worklist",
        params={"date": DEMO_WORKLIST_DAY.isoformat(), "clinician_id": "other-clinician"},
    )
    assert denied.status_code == 403
