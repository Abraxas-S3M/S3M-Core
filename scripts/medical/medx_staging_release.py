#!/usr/bin/env python3
"""MEDX synthetic staging offline release — build, preflight, install, upgrade, backup, restore."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.staging_release.backup import backup_store, restore_store  # noqa: E402
from src.medical.staging_release.exercise import run_exercise_battery  # noqa: E402
from src.medical.staging_release.lifecycle import (  # noqa: E402
    health_check,
    install_clean,
    launch_env,
    upgrade_store,
)
from src.medical.staging_release.packager import package_staging_release  # noqa: E402
from src.medical.staging_release.preflight import run_startup_preflight, schema_block_message  # noqa: E402
from src.medical.staging_release.verify_recovery import verify_recovery  # noqa: E402


def _print(data: object) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def cmd_build(args: argparse.Namespace) -> int:
    out = package_staging_release(
        Path(args.output),
        profile_path=args.profile,
        include_bootstrap_store=args.include_bootstrap,
    )
    _print(out)
    return 0


def cmd_preflight(args: argparse.Namespace) -> int:
    env = _env_from_args(args)
    report = run_startup_preflight(
        Path(args.release_dir),
        store_dir=Path(args.store_dir) if args.store_dir else None,
        profile_path=args.profile,
        env=env,
        upgrade_from_store=bool(args.upgrade),
    )
    _print(report.to_dict())
    if not report.ok:
        print(schema_block_message(report), file=sys.stderr)
    return 0 if report.ok else 1


def cmd_install(args: argparse.Namespace) -> int:
    result = install_clean(
        Path(args.release_dir),
        Path(args.store_dir),
        profile_path=args.profile,
        env=_env_from_args(args),
    )
    _print(result)
    return 0 if result.get("installed") else 1


def cmd_upgrade(args: argparse.Namespace) -> int:
    result = upgrade_store(
        Path(args.release_dir),
        Path(args.store_dir),
        profile_path=args.profile,
        env=_env_from_args(args),
    )
    _print(result)
    return 0 if result.get("upgraded") else 1


def cmd_launch(args: argparse.Namespace) -> int:
    _print(launch_env(Path(args.store_dir)))
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    body = health_check(Path(args.store_dir))
    _print(body)
    return 0 if body.get("healthy") else 1


def cmd_backup(args: argparse.Namespace) -> int:
    _print(backup_store(Path(args.store_dir), Path(args.output)))
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    _print(restore_store(Path(args.store_dir), Path(args.archive), wipe=not args.no_wipe))
    return 0


def cmd_verify_recovery(args: argparse.Namespace) -> int:
    body = verify_recovery(Path(args.store_dir), profile_path=args.profile)
    _print(body)
    return 0 if body.get("recovered") else 1


def cmd_exercise(args: argparse.Namespace) -> int:
    body = run_exercise_battery(
        Path(args.release_dir),
        Path(args.work_dir),
        profile_path=args.profile,
    )
    _print(body)
    return 0 if body.get("failed", 1) == 0 else 1


def _env_from_args(args: argparse.Namespace) -> dict[str, str]:
    env = {
        "S3M_MEDX_API_ENABLED": os.environ.get("S3M_MEDX_API_ENABLED", "true"),
        "S3M_MEDX_WORKFLOW_ENABLED": os.environ.get("S3M_MEDX_WORKFLOW_ENABLED", "true"),
        "S3M_MEDX_INFERENCE_ENABLED": os.environ.get("S3M_MEDX_INFERENCE_ENABLED", "false"),
    }
    return env


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX staging offline release operator CLI.")
    parser.add_argument("--profile", default=None, help="Override medx_staging_release.yaml path")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="Package synthetic staging release")
    build.add_argument("--output", default="dist/medx_staging_release")
    build.add_argument("--include-bootstrap", action="store_true")
    build.set_defaults(func=cmd_build)

    pre = sub.add_parser("preflight", help="Verify manifest and activation gates")
    pre.add_argument("--release-dir", required=True)
    pre.add_argument("--store-dir", default=None)
    pre.add_argument("--upgrade", action="store_true")
    pre.set_defaults(func=cmd_preflight)

    inst = sub.add_parser("install", help="Clean install into isolated store")
    inst.add_argument("--release-dir", required=True)
    inst.add_argument("--store-dir", required=True)
    inst.set_defaults(func=cmd_install)

    up = sub.add_parser("upgrade", help="Upgrade existing staging store")
    up.add_argument("--release-dir", required=True)
    up.add_argument("--store-dir", required=True)
    up.set_defaults(func=cmd_upgrade)

    launch = sub.add_parser("launch", help="Emit launch env for store")
    launch.add_argument("--store-dir", required=True)
    launch.set_defaults(func=cmd_launch)

    health = sub.add_parser("health", help="Health check staging store")
    health.add_argument("--store-dir", required=True)
    health.set_defaults(func=cmd_health)

    bk = sub.add_parser("backup", help="Backup staging store")
    bk.add_argument("--store-dir", required=True)
    bk.add_argument("--output", required=True)
    bk.set_defaults(func=cmd_backup)

    rs = sub.add_parser("restore", help="Restore staging store from archive")
    rs.add_argument("--store-dir", required=True)
    rs.add_argument("--archive", required=True)
    rs.add_argument("--no-wipe", action="store_true")
    rs.set_defaults(func=cmd_restore)

    vr = sub.add_parser("verify-recovery", help="Verify stable IDs and replay after recovery")
    vr.add_argument("--store-dir", required=True)
    vr.set_defaults(func=cmd_verify_recovery)

    ex = sub.add_parser("exercise", help="Run full verification battery")
    ex.add_argument("--release-dir", required=True)
    ex.add_argument("--work-dir", default="/tmp/medx_staging_exercise")
    ex.set_defaults(func=cmd_exercise)

    args = parser.parse_args()
    os.chdir(_REPO)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())