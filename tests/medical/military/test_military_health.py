"""MX-27 military health: exposure, readiness k-anonymity, medical board citations."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_military_routes import router
from src.medical.military.exposure import build_signature_contribution, map_exposures_to_protocols
from src.medical.military.models import ExposureEvent, K_ANONYMITY_MIN
from src.medical.military.readiness import aggregate_unit_readiness, suppress_small_cell
from src.medical.military.service import MilitaryService
from src.medical.military.store import MilitaryStore
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from tests.medical.military.conftest import make_clinician, make_commander


def test_exposure_maps_to_curated_protocols() -> None:
    events = [
        ExposureEvent(
            event_id="e1",
            location="SYN",
            period_start="2020-01-01",
            period_end="2020-06-01",
            agent_class="combustion_byproduct",
            source="iler_export",
            confidence=0.7,
        )
    ]
    mapped = map_exposures_to_protocols(events)
    assert any(p.protocol_id == "burn_pit_surveillance_v1" for p in mapped)
    sig = build_signature_contribution("syn-member-alpha", events)
    assert sig.exposure_fingerprints
    assert sig.recommended_protocols


def test_small_cell_suppression_unit_headcount(isolated_military_store: MilitaryStore) -> None:
    service = MilitaryService(store=isolated_military_store)
    commander = make_commander()
    agg = service.unit_readiness(principal=commander, unit_id="unit-charlie")
    assert agg.headcount < K_ANONYMITY_MIN
    assert agg.k_anonymity_met is False
    assert agg.suppressed_reason is not None


def test_readiness_buckets_suppress_small_counts(isolated_military_store: MilitaryStore) -> None:
    members = isolated_military_store.members_for_unit("unit-bravo")
    agg = aggregate_unit_readiness("unit-bravo", members)
    assert agg.k_anonymity_met is True
    assert agg.headcount >= K_ANONYMITY_MIN
    assert agg.counts.profile_limited is None


def test_suppress_small_cell_helper() -> None:
    assert suppress_small_cell(3, k=11) is None
    assert suppress_small_cell(12, k=11) == 12
    assert suppress_small_cell(0, k=11) == 0


def test_commander_cannot_fetch_clinician_board_packet(
    isolated_military_store: MilitaryStore,
) -> None:
    app = FastAPI()
    app.include_router(router)
    commander = make_commander()
    app.dependency_overrides[get_medx_workflow_fixture_principal] = lambda: commander
    client = TestClient(app)
    resp = client.get("/api/medical/military/medical-board/board-syn-alpha")
    assert resp.status_code == 403
    body = resp.text.lower()
    assert "diagnos" in body or "clinician" in body


def test_commander_summary_excludes_diagnoses(isolated_military_store: MilitaryStore) -> None:
    app = FastAPI()
    app.include_router(router)
    commander = make_commander()
    app.dependency_overrides[get_medx_workflow_fixture_principal] = lambda: commander
    client = TestClient(app)
    resp = client.get("/api/medical/military/medical-board/board-syn-alpha/commander-summary")
    assert resp.status_code == 200
    payload = resp.json()
    assert "conditions" not in payload
    assert payload["exposure_count"] >= 1
    dumped = json.dumps(payload).lower()
    assert "j45" not in dumped
    assert "asthma" not in dumped


def test_clinician_packet_has_citations(isolated_military_store: MilitaryStore) -> None:
    app = FastAPI()
    app.include_router(router)
    clinician = make_clinician()
    app.dependency_overrides[get_medx_workflow_fixture_principal] = lambda: clinician
    client = TestClient(app)
    resp = client.get("/api/medical/military/medical-board/board-syn-alpha")
    assert resp.status_code == 200
    packet = resp.json()
    assert packet["conditions"]
    assert packet["conditions"][0]["citations"]
    assert packet["timeline"][0]["citations"]
    assert packet["functional_limits"][0]["citations"]


def test_commander_denied_exposure_signature_route(isolated_military_store: MilitaryStore) -> None:
    app = FastAPI()
    app.include_router(router)
    commander = make_commander()
    app.dependency_overrides[get_medx_workflow_fixture_principal] = lambda: commander
    client = TestClient(app)
    resp = client.get("/api/medical/military/exposure/signature/syn-member-alpha")
    assert resp.status_code == 403
