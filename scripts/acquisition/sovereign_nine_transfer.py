#!/usr/bin/env python3
"""Operator-triggered HF→R2 transfer for one Sovereign Nine model."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.acquisition.sovereign_nine.transfer.engine import TransferRunConfig, run_model_transfer  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Transfer one Sovereign Nine model into R2 quarantine.")
    parser.add_argument("--model-id", required=True, help="Catalog model_id (e.g. gpt_oss_120b)")
    parser.add_argument("--journal", default="", help="Transfer journal JSON path")
    parser.add_argument("--catalog", default="configs/sovereign_nine/acquisition_catalog.yaml")
    parser.add_argument("--part-size-mb", type=int, default=32)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-readback", action="store_true")
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    journal = Path(args.journal or f"reports/transfer_journal_{args.model_id}.json")
    cfg = TransferRunConfig(
        model_id=args.model_id,
        journal_path=journal,
        part_size_mb=args.part_size_mb,
        verify_readback=not args.no_readback,
        dry_run=args.dry_run,
    )
    result = run_model_transfer(cfg, catalog_path=args.catalog)
    payload = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(payload, encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())