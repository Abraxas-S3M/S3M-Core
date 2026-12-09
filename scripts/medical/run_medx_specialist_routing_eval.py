#!/usr/bin/env python3
"""Run offline MEDX specialist routing eval harness — synthetic fixtures only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.handoff.eval_harness import run_harness, summarize_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX specialist routing offline eval (synthetic).")
    parser.add_argument(
        "--report",
        default="reports/medx_specialist_routing_eval.json",
        help="Machine-readable JSON report path",
    )
    parser.add_argument(
        "--fixtures",
        default="fixtures/medical/specialist_routing/expected_v1.json",
        help="Expected results fixture",
    )
    parser.add_argument(
        "--policy",
        default="configs/medical/specialist_routing_eval_v1.yaml",
        help="Routing eval policy with quality thresholds",
    )
    parser.add_argument("--no-producer-gate", action="store_true", help="Skip bad/good producer gate demo")
    args = parser.parse_args()

    report_path = (REPO_ROOT / args.report).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)

    report = run_harness(
        repo_root=REPO_ROOT,
        fixture_path=(REPO_ROOT / args.fixtures).resolve(),
        policy_path=(REPO_ROOT / args.policy).resolve(),
        include_producer_gate=not args.no_producer_gate,
    )
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    summary = summarize_report(report)
    print(summary)
    print(f"report_written={report_path}")
    return 0 if report.get("harness_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())