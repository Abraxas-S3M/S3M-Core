#!/usr/bin/env python3
"""Emit MEDX acquisition preflight report (no downloads or model execution)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.acquisition.preflight import run_acquisition_preflight  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX acquisition preflight (catalog and gates only).")
    parser.add_argument(
        "--output",
        default="reports/medx_preflight.json",
        help="Write JSON report path",
    )
    parser.add_argument(
        "--skip-r2",
        action="store_true",
        help="Skip R2 credential check (offline catalog validation)",
    )
    args = parser.parse_args()

    report = run_acquisition_preflight(skip_r2=args.skip_r2)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"written": str(out), "ready_for_transfer": report.ready_for_transfer}, indent=2))
    return 0 if report.ready_for_transfer else 1


if __name__ == "__main__":
    raise SystemExit(main())