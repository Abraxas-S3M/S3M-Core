#!/usr/bin/env python3
"""Run MEDX imaging follow-up silent pilot eval — synthetic engineering evidence only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.silent_pilot.runner import run_silent_pilot_eval, summarize_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX silent pilot synthetic eval (engineering only).")
    parser.add_argument(
        "--report",
        default="reports/medx_silent_pilot_eval.json",
        help="Machine-readable JSON report path",
    )
    args = parser.parse_args()

    report_path = (REPO_ROOT / args.report).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)

    report = run_silent_pilot_eval(repo_root=REPO_ROOT)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(summarize_report(report))
    print(f"report_written={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())