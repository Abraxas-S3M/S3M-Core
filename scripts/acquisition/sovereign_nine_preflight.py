#!/usr/bin/env python3
"""Emit Sovereign Nine read-only acquisition preflight report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.acquisition.sovereign_nine.preflight import run_sovereign_nine_preflight  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Sovereign Nine acquisition preflight (read-only).")
    parser.add_argument(
        "--catalog",
        default="configs/sovereign_nine/acquisition_catalog.yaml",
        help="Acquisition catalog YAML path",
    )
    parser.add_argument(
        "--output",
        default="reports/sovereign_nine_preflight.json",
        help="Write JSON report here",
    )
    parser.add_argument(
        "--skip-r2",
        action="store_true",
        help="Skip live R2 Le Chonk inventory (HF upstream still verified)",
    )
    args = parser.parse_args()

    report = run_sovereign_nine_preflight(catalog_path=args.catalog, skip_r2=args.skip_r2)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"written": str(out), "status": report.status, "ready_for_full_transfer": report.ready_for_full_transfer}))
    return 0 if report.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())