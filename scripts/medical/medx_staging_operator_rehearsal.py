#!/usr/bin/env python3
"""MEDX hospital staging operator rehearsal — failure injection and recovery (synthetic site)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.fhir.staging_config import apply_pilot_database_env
from src.medical.fhir.staging_operator_rehearsal import MedxStagingOperatorRehearsal
from src.medical.pilot.scorecard import ReadinessScorecardBuilder
from src.medical.pilot.store_layout import default_layout


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def _rehearsal_from_env(*, fresh: bool) -> MedxStagingOperatorRehearsal:
    apply_pilot_database_env(force=False)
    return MedxStagingOperatorRehearsal(
        intake_db=os.environ["S3M_MEDX_FHIR_INTAKE_DB"],
        checkpoint_db=os.environ["S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB"],
        profile_db=os.environ["S3M_MEDX_PROFILE_DB"],
        persistence_db=os.environ["MEDX_DB_PATH"],
        follow_up_db=os.environ.get("S3M_MEDX_FOLLOW_UP_DB"),
        case_db=os.environ.get("S3M_MEDX_CASE_DB"),
        change_brief_db=os.environ.get("MEDX_WORKFLOW_DB_PATH"),
        fresh_stores=fresh,
    )


def cmd_baseline(args: argparse.Namespace) -> int:
    drill = _rehearsal_from_env(fresh=args.fresh)
    _print_json(drill.establish_baseline())
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    drill = _rehearsal_from_env(fresh=args.fresh)
    result = drill.run_all_scenarios()
    _print_json(result)
    if args.write_scorecard:
        layout = default_layout(args.pilot_run_id)
        layout.ensure_dirs()
        ReadinessScorecardBuilder(layout=layout).attach_staging_operator_drill(result)
    return 0 if result.get("failed", 0) == 0 else 1


def cmd_status(args: argparse.Namespace) -> int:
    from src.medical.fhir.staging_checkpoint import get_staging_checkpoint_store
    from src.medical.fhir.staging_operator_snapshot import build_operator_site_snapshot

    apply_pilot_database_env(force=False)
    cp = get_staging_checkpoint_store()
    _print_json(build_operator_site_snapshot(cp))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX staging operator rehearsal (site-synthetic-hospital-01).")
    parser.add_argument("--fresh", action="store_true", help="Wipe pilot SQLite stores before baseline/drills")
    parser.add_argument("--pilot-run-id", default="local", help="Pilot scorecard run id when --write-scorecard")
    parser.add_argument("--write-scorecard", action="store_true", help="Merge drill into readiness_scorecard.json")
    sub = parser.add_subparsers(dest="command", required=True)

    base = sub.add_parser("baseline", help="Establish verified checkpoint from staging sync + handoff")
    base.set_defaults(func=cmd_baseline)

    run = sub.add_parser("run", help="Run all controlled failure scenarios")
    run.add_argument("--fresh", action="store_true", help="Wipe pilot SQLite stores before drills")
    run.set_defaults(func=cmd_run)

    st = sub.add_parser("status", help="Print operator site snapshot")
    st.set_defaults(func=cmd_status)

    args = parser.parse_args()
    os.chdir(_REPO)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())