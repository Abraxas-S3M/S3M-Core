#!/usr/bin/env python3
"""Run MX-34 synthetic journeys A–D and print JSON summary (fixture mode, no network)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.e2e.bootstrap import ensure_e2e_consent_grants  # noqa: E402
from src.medical.e2e.journeys import run_all_journeys  # noqa: E402
from src.medical.e2e.release_checks import run_release_safety_checks  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MX-34 synthetic e2e journeys (offline).")
    parser.add_argument(
        "--db",
        default="data/medical/e2e_demo/workflow.sqlite3",
        help="Workflow SQLite path for genomics journey D (created under data/medical/).",
    )
    args = parser.parse_args()
    os.environ.setdefault("S3M_MEDX_API_ENABLED", "true")
    os.environ.setdefault("S3M_MEDX_WORKFLOW_ENABLED", "true")
    os.environ.setdefault("S3M_MEDX_INFERENCE_ENABLED", "false")
    db = Path(args.db).expanduser().resolve()
    db.parent.mkdir(parents=True, exist_ok=True)
    os.environ["S3M_MEDX_DEMO_DB"] = str(db)
    ensure_e2e_consent_grants(data_root=db.parent)

    journeys = run_all_journeys(workflow_db_path=str(db))
    safety = run_release_safety_checks()
    summary = {
        "journeys": [j.to_dict() for j in journeys],
        "release_checks": safety.to_dict(),
        "all_passed": all(j.passed for j in journeys) and safety.passed,
    }
    print(json.dumps(summary, indent=2))
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
