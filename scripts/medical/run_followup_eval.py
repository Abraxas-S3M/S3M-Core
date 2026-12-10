#!/usr/bin/env python3
"""Run imaging follow-up extraction eval across registered providers (synthetic dataset)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.model_gateway.eval.runner import (  # noqa: E402
    default_provider_ids,
    run_followup_eval,
)
from src.medical.model_gateway.producers.registry import PRODUCER_ID_DETERMINISTIC  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX follow-up extraction provider eval.")
    parser.add_argument(
        "--dataset",
        default=str(REPO_ROOT / "fixtures/medical/eval/followup_reports_v1"),
        help="Dataset root (manifest + reports.jsonl + gold_labels.json)",
    )
    parser.add_argument(
        "--output-dir",
        default=str(REPO_ROOT / "artifacts/medical/eval"),
        help="Scorecard output directory (gitignored when large)",
    )
    parser.add_argument(
        "--providers",
        default=",".join(default_provider_ids()),
        help="Comma-separated provider ids",
    )
    args = parser.parse_args()

    provider_ids = [p.strip() for p in args.providers.split(",") if p.strip()]
    if not provider_ids:
        provider_ids = [PRODUCER_ID_DETERMINISTIC]

    result = run_followup_eval(
        dataset_root=Path(args.dataset).resolve(),
        output_dir=Path(args.output_dir).resolve(),
        provider_ids=provider_ids,
    )
    print(json.dumps({k: v for k, v in result.items() if k != "providers"}, indent=2))
    print(f"providers_evaluated={len(result['providers'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())