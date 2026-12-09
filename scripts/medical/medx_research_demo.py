#!/usr/bin/env python3
"""Executable MEDX research workspace demo — synthetic aggregates only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.pet.principal import MedxPrincipal
from src.medical.research.fixtures import seed_research_demo
from src.medical.research.repository import ResearchRepository
from src.medical.research.service import MedxResearchWorkspaceService


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX research workspace synthetic demo")
    parser.add_argument("--tenant", default="tenant-medx-research-demo")
    args = parser.parse_args()

    repo = ResearchRepository()
    meta = seed_research_demo(repo, tenant_id=args.tenant)
    principal = MedxPrincipal(
        tenant_id=args.tenant,
        actor_id="demo-researcher",
        allowed_patient_ids=frozenset({"*"}),
        role="researcher",
    )
    reviewer = MedxPrincipal(
        tenant_id=args.tenant,
        actor_id="demo-reviewer",
        allowed_patient_ids=frozenset({"*"}),
        role="auditor",
    )
    svc = MedxResearchWorkspaceService(repo)

    approval = meta["active_approvals"]["cohort_completeness_assessment"]
    begun = svc.begin_run(principal, study_approval_id=approval)
    run_id = begun["run"]["run_id"]
    svc.execute_run(principal, run_id=run_id)
    svc.review_run(reviewer, run_id=run_id)
    repro = svc.reproduce_run(principal, run_id=run_id)
    export = svc.export_run(principal, run_id=run_id)

    print(
        json.dumps(
            {
                "seed": meta,
                "reviewed_run_id": run_id,
                "reproduced": repro.get("reproduced"),
                "export_schema": export.get("export_schema_version"),
                "synthetic_non_identifying": True,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())