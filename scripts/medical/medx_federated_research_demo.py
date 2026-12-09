#!/usr/bin/env python3
"""Two-site federated research demonstration — records measured results for MEDX_RESEARCH_HANDOFF."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.medical.federated_research.constants import (  # noqa: E402
    COHORT_IMAGING_FOLLOWUP_V1,
    COHORT_IMAGING_FOLLOWUP_V1_REVISION,
    OUTCOME_FOLLOWUP_CT_V1,
    QUERY_TEMPLATE_FOLLOWUP_RATE,
    SITE_ALPHA,
    SITE_BRAVO,
)
from src.medical.federated_research.coordinator import FederatedResearchCoordinator  # noqa: E402
from src.medical.federated_research.coordinator_store import FederatedCoordinatorStore  # noqa: E402
from src.medical.federated_research.site_executor import FederatedSiteExecutor  # noqa: E402
from src.medical.federated_research.site_store import FederatedSiteStore  # noqa: E402
from src.medical.federated_research.synthetic_data import seed_site_alpha, seed_site_bravo  # noqa: E402


def _dimensions() -> Dict[str, str]:
    return {
        "cohort_revision": COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        "outcome_definition_version": OUTCOME_FOLLOWUP_CT_V1,
    }


def _stack(data_root: Path) -> Dict[str, Any]:
    alpha_store = FederatedSiteStore(data_root / "site-alpha.db")
    bravo_store = FederatedSiteStore(data_root / "site-bravo.db")
    coord_store = FederatedCoordinatorStore(data_root / "coordinator.db")
    return {
        "alpha": FederatedSiteExecutor(alpha_store),
        "bravo": FederatedSiteExecutor(bravo_store),
        "alpha_store": alpha_store,
        "bravo_store": bravo_store,
        "coord": FederatedResearchCoordinator(coord_store),
    }


def _dispatch(
    coord: FederatedResearchCoordinator,
    *,
    run_id: str,
    site_id: str,
    executor: FederatedSiteExecutor,
    grant_id: str,
) -> Dict[str, Any]:
    tenant = "tenant-synthetic-alpha" if site_id == SITE_ALPHA else "tenant-synthetic-bravo"
    return coord.dispatch_site(
        run_id=run_id,
        site_id=site_id,
        grant_id=grant_id,
        tenant_id=tenant,
        actor_id="research-coordinator",
        execute_fn=executor.execute,
    )


def run_scenarios(data_root: Path, *, api_probe: bool) -> Dict[str, Any]:
    if data_root.exists():
        shutil.rmtree(data_root)
    data_root.mkdir(parents=True, exist_ok=True)
    stack = _stack(data_root)
    results: Dict[str, Any] = {"data_root": str(data_root), "scenarios": {}}

    # Primary two-site successful question
    seed_site_alpha(stack["alpha_store"])
    seed_site_bravo(stack["bravo_store"], variant="full")
    run_primary = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        bounded_parameters={"max_window_days": 120},
        run_id=run_primary,
    )
    a = _dispatch(stack["coord"], run_id=run_primary, site_id=SITE_ALPHA, executor=stack["alpha"], grant_id="grant-alpha-imaging-v1")
    b = _dispatch(stack["coord"], run_id=run_primary, site_id=SITE_BRAVO, executor=stack["bravo"], grant_id="grant-bravo-imaging-v1")
    summary = stack["coord"].summarize_run(run_primary)
    audit = stack["coord"].persisted_data_audit(run_primary)
    results["scenarios"]["primary_two_site"] = {
        "run_id": run_primary,
        "alpha_status": a["envelope"]["status"],
        "bravo_status": b["envelope"]["status"],
        "combined_permitted": summary["summary"]["combined_permitted"],
        "combined_aggregates": summary["summary"]["combined_aggregates"],
        "audit_violations": audit["envelope_violations"],
    }

    # Suppressed site (small cohort)
    seed_site_bravo(stack["bravo_store"], variant="small")
    run_sup = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        run_id=run_sup,
    )
    sup = _dispatch(stack["coord"], run_id=run_sup, site_id=SITE_BRAVO, executor=stack["bravo"], grant_id="grant-bravo-imaging-v1")
    results["scenarios"]["suppressed_site"] = {"status": sup["envelope"]["status"], "aggregates": sup["envelope"]["aggregates"]}

    # Unavailable site
    seed_site_bravo(stack["bravo_store"], variant="unavailable")
    run_un = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        run_id=run_un,
    )
    un = _dispatch(stack["coord"], run_id=run_un, site_id=SITE_BRAVO, executor=stack["bravo"], grant_id="grant-bravo-imaging-v1")
    results["scenarios"]["unavailable_site"] = {"status": un["envelope"]["status"]}

    # Incompatible outcome definition (bravo grant v2, request v1)
    seed_site_bravo(stack["bravo_store"], variant="incompatible")
    run_inc = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        run_id=run_inc,
    )
    inc = _dispatch(stack["coord"], run_id=run_inc, site_id=SITE_BRAVO, executor=stack["bravo"], grant_id="grant-bravo-imaging-v1")
    seed_site_alpha(stack["alpha_store"])
    inc_a = _dispatch(stack["coord"], run_id=run_inc, site_id=SITE_ALPHA, executor=stack["alpha"], grant_id="grant-alpha-imaging-v1")
    inc_summary = stack["coord"].summarize_run(run_inc)
    results["scenarios"]["incompatible_outcome"] = {
        "alpha_status": inc_a["envelope"]["status"],
        "bravo_status": inc["envelope"]["status"],
        "combined_permitted": inc_summary["summary"]["combined_permitted"],
        "withheld_reason": inc_summary["summary"]["combined_withheld_reason"],
    }

    # Partial completion
    seed_site_bravo(stack["bravo_store"], variant="partial")
    run_part = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        run_id=run_part,
    )
    part = _dispatch(stack["coord"], run_id=run_part, site_id=SITE_BRAVO, executor=stack["bravo"], grant_id="grant-bravo-imaging-v1")
    results["scenarios"]["partial_completion"] = {"status": part["envelope"]["status"]}

    # Failed authorization (wrong tenant)
    seed_site_bravo(stack["bravo_store"], variant="full")
    run_auth = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        run_id=run_auth,
    )
    denied = stack["coord"].dispatch_site(
        run_id=run_auth,
        site_id=SITE_BRAVO,
        grant_id="grant-bravo-imaging-v1",
        tenant_id="tenant-wrong",
        actor_id="research-coordinator",
        execute_fn=stack["bravo"].execute,
    )
    results["scenarios"]["failed_authorization"] = {"status": denied["envelope"]["status"]}

    # Repeated equivalent requests (budget exhaustion → suppressed)
    run_rep = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        run_id=run_rep,
    )
    reps: List[str] = []
    for i in range(4):
        r = stack["coord"].dispatch_site(
            run_id=run_rep,
            site_id=SITE_ALPHA,
            grant_id="grant-alpha-imaging-v1",
            tenant_id="tenant-synthetic-alpha",
            actor_id="research-coordinator",
            execute_fn=stack["alpha"].execute,
            force_redispatch=i > 0,
        )
        reps.append(r["envelope"]["status"])
    results["scenarios"]["repeated_equivalent_queries"] = {"statuses": reps}

    # Idempotent retry after coordinator restart (new coordinator object, same DB)
    run_idle = str(uuid.uuid4())
    stack["coord"].start_run(
        cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
        cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
        template_id=QUERY_TEMPLATE_FOLLOWUP_RATE,
        dimensions=_dimensions(),
        run_id=run_idle,
    )
    first = _dispatch(stack["coord"], run_id=run_idle, site_id=SITE_ALPHA, executor=stack["alpha"], grant_id="grant-alpha-imaging-v1")
    restarted = FederatedResearchCoordinator(FederatedCoordinatorStore(data_root / "coordinator.db"))
    second = _dispatch(restarted, run_id=run_idle, site_id=SITE_ALPHA, executor=stack["alpha"], grant_id="grant-alpha-imaging-v1")
    results["scenarios"]["idempotent_coordinator_restart"] = {
        "first_status": first["envelope"]["status"],
        "replay": second.get("idempotent_replay"),
        "aggregates_match": first["envelope"]["aggregates"] == second["envelope"]["aggregates"],
    }

    if api_probe:
        os.environ["S3M_MEDX_API_ENABLED"] = "true"
        os.environ["S3M_MEDX_FEDERATED_DATA"] = str(data_root / "api_copy")
        from fastapi.testclient import TestClient  # noqa: E402
        from src.api.server import app  # noqa: E402

        api_root = Path(os.environ["S3M_MEDX_FEDERATED_DATA"])
        if api_root.exists():
            shutil.rmtree(api_root)
        client = TestClient(app)
        reset = client.post("/api/medx/research/federated/demo/reset")
        run_body = {
            "cohort_id": COHORT_IMAGING_FOLLOWUP_V1,
            "cohort_revision": COHORT_IMAGING_FOLLOWUP_V1_REVISION,
            "template_id": QUERY_TEMPLATE_FOLLOWUP_RATE,
            "dimensions": _dimensions(),
        }
        started = client.post("/api/medx/research/federated/runs", json=run_body)
        run_id = started.json()["run_id"]
        d1 = client.post(
            f"/api/medx/research/federated/runs/{run_id}/sites/site-alpha/dispatch",
            json={"grant_id": "grant-alpha-imaging-v1", "tenant_id": "tenant-synthetic-alpha", "actor_id": "research-coordinator"},
        )
        audit_resp = client.get(f"/api/medx/research/federated/runs/{run_id}/audit")
        results["scenarios"]["api_envelope_audit"] = {
            "reset_status": reset.status_code,
            "dispatch_status": d1.status_code,
            "audit_violations": audit_resp.json().get("envelope_violations"),
            "envelope_keys": sorted(d1.json()["envelope"].keys()),
        }

    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", default="data/federated_research_handoff")
    parser.add_argument("--json-out", default="data/federated_research_handoff/measured_results.json")
    parser.add_argument("--api-probe", action="store_true")
    args = parser.parse_args()
    measured = run_scenarios(Path(args.data_root), api_probe=args.api_probe)
    out = Path(args.json_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(measured, indent=2), encoding="utf-8")
    print(json.dumps(measured, indent=2))


if __name__ == "__main__":
    main()