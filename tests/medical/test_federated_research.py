"""Federated synthetic research — two-site coordinator envelope and release policy."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import pytest

from src.medical.federated_research.constants import (
    COHORT_IMAGING_FOLLOWUP_V1,
    COHORT_IMAGING_FOLLOWUP_V1_REVISION,
    OUTCOME_FOLLOWUP_CT_V1,
    QUERY_TEMPLATE_FOLLOWUP_RATE,
    SITE_ALPHA,
    SITE_BRAVO,
)
from src.medical.federated_research.coordinator import FederatedResearchCoordinator
from src.medical.federated_research.coordinator_store import FederatedCoordinatorStore
from src.medical.federated_research.models import assert_coordinator_safe_envelope
from src.medical.federated_research.site_executor import FederatedSiteExecutor
from src.medical.federated_research.site_store import FederatedSiteStore
from src.medical.federated_research.synthetic_data import seed_site_alpha, seed_site_bravo


@pytest.fixture()
def fed_tmp(tmp_path: Path) -> Path:
    root = tmp_path / "fed"
    root.mkdir()
    yield root
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


def _dims() -> dict[str, str]:
    return {
        "cohort_revision": COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        "outcome_definition_version": OUTCOME_FOLLOWUP_CT_V1,
    }


def _stack(root: Path) -> dict:
    alpha_store = FederatedSiteStore(root / "site-alpha.db")
    bravo_store = FederatedSiteStore(root / "site-bravo.db")
    coord_store = FederatedCoordinatorStore(root / "coordinator.db")
    return {
        "alpha_store": alpha_store,
        "bravo_store": bravo_store,
        "alpha": FederatedSiteExecutor(alpha_store),
        "bravo": FederatedSiteExecutor(bravo_store),
        "coord": FederatedResearchCoordinator(coord_store),
    }


def test_primary_two_site_combined(fed_tmp: Path) -> None:
    s = _stack(fed_tmp)
    seed_site_alpha(s["alpha_store"])
    seed_site_bravo(s["bravo_store"], variant="full")
    run_id = str(uuid.uuid4())
    s["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dims(),
        run_id=run_id,
    )
    a = s["coord"].dispatch_site(
        run_id=run_id,
        site_id=SITE_ALPHA,
        grant_id="grant-alpha-imaging-v1",
        tenant_id="tenant-synthetic-alpha",
        actor_id="research-coordinator",
        execute_fn=s["alpha"].execute,
    )
    b = s["coord"].dispatch_site(
        run_id=run_id,
        site_id=SITE_BRAVO,
        grant_id="grant-bravo-imaging-v1",
        tenant_id="tenant-synthetic-bravo",
        actor_id="research-coordinator",
        execute_fn=s["bravo"].execute,
    )
    assert a["envelope"]["status"] == "completed"
    assert b["envelope"]["status"] == "completed"
    summary = s["coord"].summarize_run(run_id)["summary"]
    assert summary["combined_permitted"] is True
    assert summary["combined_aggregates"]["eligible_count"] == 23
    assert summary["combined_aggregates"]["observed_outcome_count"] == 15


def test_suppressed_small_site(fed_tmp: Path) -> None:
    s = _stack(fed_tmp)
    seed_site_bravo(s["bravo_store"], variant="small")
    run_id = str(uuid.uuid4())
    s["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dims(),
        run_id=run_id,
    )
    env = s["coord"].dispatch_site(
        run_id=run_id,
        site_id=SITE_BRAVO,
        grant_id="grant-bravo-imaging-v1",
        tenant_id="tenant-synthetic-bravo",
        actor_id="research-coordinator",
        execute_fn=s["bravo"].execute,
    )["envelope"]
    assert env["status"] == "suppressed"
    assert env["aggregates"] == {}


def test_coordinator_envelope_has_no_row_level_keys(fed_tmp: Path) -> None:
    s = _stack(fed_tmp)
    seed_site_alpha(s["alpha_store"])
    run_id = str(uuid.uuid4())
    s["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dims(),
        run_id=run_id,
    )
    s["coord"].dispatch_site(
        run_id=run_id,
        site_id=SITE_ALPHA,
        grant_id="grant-alpha-imaging-v1",
        tenant_id="tenant-synthetic-alpha",
        actor_id="research-coordinator",
        execute_fn=s["alpha"].execute,
    )
    audit = s["coord"].persisted_data_audit(run_id)
    assert audit["envelope_violations"] == []


def test_idempotent_dispatch(fed_tmp: Path) -> None:
    s = _stack(fed_tmp)
    seed_site_alpha(s["alpha_store"])
    run_id = str(uuid.uuid4())
    s["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dims(),
        run_id=run_id,
    )
    first = s["coord"].dispatch_site(
        run_id=run_id,
        site_id=SITE_ALPHA,
        grant_id="grant-alpha-imaging-v1",
        tenant_id="tenant-synthetic-alpha",
        actor_id="research-coordinator",
        execute_fn=s["alpha"].execute,
    )
    second = s["coord"].dispatch_site(
        run_id=run_id,
        site_id=SITE_ALPHA,
        grant_id="grant-alpha-imaging-v1",
        tenant_id="tenant-synthetic-alpha",
        actor_id="research-coordinator",
        execute_fn=s["alpha"].execute,
    )
    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    assert second["envelope"] == first["envelope"]


def test_api_federated_routes(tmp_path: Path) -> None:
    import os

    api_root = tmp_path / "api_fed"
    os.environ["S3M_MEDX_API_ENABLED"] = "true"
    os.environ["S3M_MEDX_FEDERATED_DATA"] = str(api_root)
    from fastapi.testclient import TestClient

    from src.api.medical_federated_research_routes import _demo_stack
    from src.api.server import app

    _demo_stack.cache_clear()
    client = TestClient(app)
    assert client.post("/api/medx/research/federated/demo/reset").status_code == 200
    started = client.post(
        "/api/medx/research/federated/runs",
        json={
            "cohort_id": COHORT_IMAGING_FOLLOWUP_V1,
            "cohort_revision": COHORT_IMAGING_FOLLOWUP_V1_REVISION,
            "template_id": QUERY_TEMPLATE_FOLLOWUP_RATE,
            "dimensions": _dims(),
        },
    )
    run_id = started.json()["run_id"]
    dispatch = client.post(
        f"/api/medx/research/federated/runs/{run_id}/sites/site-alpha/dispatch",
        json={
            "grant_id": "grant-alpha-imaging-v1",
            "tenant_id": "tenant-synthetic-alpha",
            "actor_id": "research-coordinator",
        },
    )
    envelope = dispatch.json()["envelope"]
    assert assert_coordinator_safe_envelope(envelope) == []
    audit = client.get(f"/api/medx/research/federated/runs/{run_id}/audit").json()
    assert audit["envelope_violations"] == []
    assert "patient_id" not in json.dumps(envelope)
