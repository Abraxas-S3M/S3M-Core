#!/usr/bin/env python3
"""Run Prompt 57 care episode browser acceptance and write versioned report."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.care_episode_acceptance.bootstrap import bootstrap_isolated_release
from src.medical.care_episode_acceptance.layout import default_care_episode_layout
from src.medical.care_episode_acceptance.report import build_acceptance_report


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX care episode browser acceptance (Prompt 57).")
    parser.add_argument("--run-id", default="care-episode-acceptance")
    parser.add_argument("--skip-browser", action="store_true", help="Bootstrap only; skip Playwright pytest.")
    parser.add_argument("--with-hospital-rehearsal", action="store_true")
    args = parser.parse_args()

    layout = default_care_episode_layout(args.run_id)
    manifest = bootstrap_isolated_release(
        layout,
        run_hospital_api_rehearsal=args.with_hospital_rehearsal,
        operator_paused=True,
    )
    print(json.dumps({"bootstrap": manifest}, indent=2, sort_keys=True))

    if args.skip_browser:
        return 0

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "tests/medical/browser/test_medx_care_episode_browser_acceptance.py",
    ]
    proc = subprocess.run(cmd, cwd=str(_REPO), env={**dict(**__import__("os").environ), "PYTHONPATH": str(_REPO)})
    report_path = layout.acceptance_report
    if report_path.is_file():
        print(f"acceptance_report={report_path}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())