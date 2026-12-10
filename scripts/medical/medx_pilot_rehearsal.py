#!/usr/bin/env python3
"""MEDX synthetic pilot rehearsal CLI — Prompts 21–29, no model weights or real PHI."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.hospital_acceptance.rehearsal import HospitalAcceptanceRehearsal
from src.medical.pilot.rehearsal import MedxPilotRehearsal, get_pilot_rehearsal
from src.medical.pilot.scorecard import ReadinessScorecardBuilder
from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout, default_layout


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def cmd_launch_env(args: argparse.Namespace) -> int:
    layout = default_layout(args.run_id)
    if args.fresh:
        layout.unlink_all()
    layout.ensure_dirs()
    apply_layout(layout)
    _print_json({"launch": True, "store_root": str(layout.root), "env": layout.as_env()})
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    rehearsal = MedxPilotRehearsal(default_layout(args.run_id))
    _print_json(rehearsal.reset_all_stores())
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    rehearsal = MedxPilotRehearsal(default_layout(args.run_id))
    rehearsal.reset_all_stores()
    _print_json(rehearsal.seed_companion_genetics_research())
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    rehearsal = MedxPilotRehearsal(default_layout(args.run_id))
    result = rehearsal.run_full_rehearsal(write_scorecard=not args.skip_scorecard)
    _print_json(result)
    return 0 if (result.get("resilience") or {}).get("failed", 0) == 0 else 1


def cmd_resilience(args: argparse.Namespace) -> int:
    layout = default_layout(args.run_id)
    apply_layout(layout)
    rehearsal = MedxPilotRehearsal(layout)
    rehearsal.reset_all_stores()
    _print_json(rehearsal.run_resilience())
    return 0


def cmd_scorecard(args: argparse.Namespace) -> int:
    layout = default_layout(args.run_id)
    checkpoint = layout.checkpoint_file
    rehearsal = {}
    if checkpoint.is_file():
        rehearsal = json.loads(checkpoint.read_text(encoding="utf-8"))
    card = ReadinessScorecardBuilder(layout=layout).build_from_rehearsal(rehearsal)
    _print_json(card)
    return 0


def cmd_hospital_acceptance(args: argparse.Namespace) -> int:
    from src.medical.hospital_acceptance.store_layout import default_hospital_layout
    from src.medical.service_line_pilot.constants import SCENARIO_CONNECTED
    from src.medical.service_line_pilot.rehearsal import ServiceLinePilotRehearsal
    from src.medical.service_line_pilot.store_layout import default_service_line_layout

    scenario = (getattr(args, "scenario", None) or "").strip()

    if scenario == SCENARIO_CONNECTED:
        layout = default_service_line_layout(args.run_id)
        rehearsal = ServiceLinePilotRehearsal(layout)
        if getattr(args, "reset_only", False):
            _print_json(rehearsal.reset())
            return 0
        result = rehearsal.run(
            scenario=scenario,
            patient_locale=getattr(args, "patient_locale", "en") or "en",
            write_record=not args.skip_record,
            run_pytest=args.with_pytest,
        )
        _print_json(result)
        failed = int((result.get("summary") or {}).get("checks_failed", 0))
        return 0 if failed == 0 else 1

    if scenario and scenario not in ("", "integration", "hospital-integration"):
        print(f"unknown hospital-acceptance scenario: {scenario}", file=sys.stderr)
        return 2

    rehearsal = HospitalAcceptanceRehearsal(default_hospital_layout(args.run_id))
    result = rehearsal.run(write_record=not args.skip_record, run_pytest=args.with_pytest)
    _print_json(result)
    failed = int((result.get("summary") or {}).get("checks_failed", 0))
    return 0 if failed == 0 else 1


def cmd_replay_checkpoint(args: argparse.Namespace) -> int:
    layout = default_layout(args.run_id)
    if not layout.checkpoint_file.is_file():
        print("checkpoint missing", file=sys.stderr)
        return 2
    _print_json(json.loads(layout.checkpoint_file.read_text(encoding="utf-8")))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX synthetic pilot rehearsal (integrated build).")
    parser.add_argument("--run-id", default="local", help="Isolated store subdirectory name")
    sub = parser.add_subparsers(dest="command", required=True)

    launch = sub.add_parser("launch-env", help="Print isolated env paths (use eval or export)")
    launch.add_argument("--fresh", action="store_true")
    launch.set_defaults(func=cmd_launch_env)

    reset = sub.add_parser("reset", help="Wipe pilot SQLite stores")
    reset.set_defaults(func=cmd_reset)

    seed = sub.add_parser("seed", help="Seed companion, genomics, and research fixtures")
    seed.set_defaults(func=cmd_seed)

    run = sub.add_parser("run", help="Full rehearsal + resilience + scorecard")
    run.add_argument("--skip-scorecard", action="store_true")
    run.set_defaults(func=cmd_run)

    res = sub.add_parser("resilience", help="Operational resilience battery only")
    res.set_defaults(func=cmd_resilience)

    sc = sub.add_parser("scorecard", help="Regenerate readiness scorecard from checkpoint")
    sc.set_defaults(func=cmd_scorecard)

    replay = sub.add_parser("replay-checkpoint", help="Print saved rehearsal checkpoint JSON")
    replay.set_defaults(func=cmd_replay_checkpoint)

    hosp = sub.add_parser(
        "hospital-acceptance",
        help="Synthetic hospital integration rehearsal (prompts 41–50); legacy pilot scenarios unchanged",
    )
    hosp.add_argument("--skip-record", action="store_true", help="Do not write hospital_acceptance_record.json")
    hosp.add_argument("--with-pytest", action="store_true", help="Embed pytest result in acceptance record")
    hosp.add_argument(
        "--scenario",
        default="",
        help="Named rehearsal scenario (default: prompts 41–50 integration). "
        "Use service-line-connected for prompts 51–59 service-line pilot.",
    )
    hosp.add_argument(
        "--patient-locale",
        default="en",
        choices=("en", "ar"),
        help="Patient companion response language for service-line-connected scenario",
    )
    hosp.add_argument(
        "--reset-only",
        action="store_true",
        help="Wipe stores only (service-line-connected scenario)",
    )
    hosp.set_defaults(func=cmd_hospital_acceptance)

    args = parser.parse_args()
    os.chdir(_REPO)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())