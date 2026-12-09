"""MEDX specialist routing and arbitration offline eval harness."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.medical.handoff.bad_producer_fixture import build_known_bad_producer_contract
from src.medical.handoff.eval_harness import run_harness, run_producer_gate_demo, summarize_report
from src.medical.handoff.eval_synthetic_cases import CASE_BUILDERS, build_case_near_identical_a, build_case_near_identical_b
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract
from src.medical.handoff.routing_arbitration import arbitrate_specialist_producer, route_specialist_producer
from src.medical.handoff.specialist_producer import validate_producer_contract
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.checkpoint_service import submit_producer_contract
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def medx_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "medx_routing_eval.db"
    monkeypatch.setenv("MEDX_DB_PATH", str(db))
    clear_medx_store_singleton()
    yield db
    clear_medx_store_singleton()


@pytest.fixture
def clinician() -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="clin-eval",
        tenant_id="tenant-a",
        capabilities=frozenset(
            {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.ASSIGNMENT, MedxCapability.IMPORT}
        ),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"synthea", "medplum"}),
        auth_source="test",
    )


def test_known_bad_producer_fails_gate() -> None:
    contract = build_known_bad_producer_contract(tenant_id="tenant-a", seed=42)
    results = validate_producer_contract(contract)
    assert any(not r.passed for r in results)


def test_deterministic_producer_passes_gate_except_inference() -> None:
    contract = build_deterministic_producer_contract(tenant_id="tenant-a", seed=42)
    results = validate_producer_contract(contract)
    assert all(r.passed for r in results if r.check != "model_inference_allowed")
    inference = next(r for r in results if r.check == "model_inference_allowed")
    assert inference.passed is False


def test_near_identical_cases_diverge_on_missing_hba1c() -> None:
    a = build_case_near_identical_a()
    b = build_case_near_identical_b()
    route_a = route_specialist_producer(a.contract, checkpoint_id=a.runtime.checkpoint_id)
    route_b = route_specialist_producer(b.contract, checkpoint_id=b.runtime.checkpoint_id)
    assert route_a.routing_decision == "route_specialist_queue"
    assert route_b.routing_decision == "abstain"
    assert route_a.routing_decision != route_b.routing_decision


def test_arbitration_entry_points_cover_synthetic_case_ids() -> None:
    for case_id, builder in CASE_BUILDERS.items():
        built = builder()
        outcome = arbitrate_specialist_producer(
            built.contract,
            principal=built.runtime.principal,
            checkpoint_id=built.runtime.checkpoint_id,
            grant_revoked=built.runtime.grant_revoked,
            routing_timeout_exceeded=built.runtime.routing_timeout_exceeded,
        )
        assert outcome.routing.bounded_task == built.contract.bounded_task
        assert outcome.latency_ms >= 0.0


def test_full_harness_matches_expected_fixtures() -> None:
    report = run_harness()
    assert report["live_model_execution_disabled"] is True
    assert report["release_decision_independent"] is True
    assert report["producer_gate_demo"]["bad_gate_passed"] is False
    assert report["producer_gate_demo"]["good_gate_passed"] is True
    assert report["harness_passed"] is True
    assert report["metrics"]["case_failures"] == []
    assert "fixture_hashes" in report
    assert "offline_execution_command" in report
    summary = summarize_report(report)
    assert "MEDX specialist routing eval" in summary


def test_harness_report_round_trip_json() -> None:
    report = run_harness(include_producer_gate=False)
    encoded = json.dumps(report)
    parsed = json.loads(encoded)
    assert parsed["harness_version"]


def test_submit_producer_through_checkpoint_service(medx_db: Path, clinician: MedxWorkflowPrincipal) -> None:
    store = MedxPersistenceStore(medx_db)
    good = build_deterministic_producer_contract(tenant_id=clinician.tenant_id, seed=7)
    out = submit_producer_contract(principal=clinician, store=store, contract_body=good.to_dict())
    assert out["model_execution_blocked"] is True
    assert out["findings_materialized"] >= 1
    store.close()


def test_producer_gate_demo_matches_expectations() -> None:
    gate = run_producer_gate_demo(tenant_id="tenant-a")
    assert gate["bad_gate_passed"] is False
    assert gate["good_gate_passed"] is True