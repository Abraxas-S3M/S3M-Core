#!/usr/bin/env python3
"""Generate fixed-seed synthetic Synthea-style cohort JSON for Medplum staging (no PHI)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.fhir.synthea_cohort import SyntheaCohortSpec, write_cohort_artifacts


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate MX-24 synthetic Synthea cohort artifacts.")
    parser.add_argument("--seed", type=int, default=None, help="Override configured cohort seed")
    parser.add_argument("--population", type=int, default=None, help="Override cohort size (default 200)")
    args = parser.parse_args()
    spec = SyntheaCohortSpec.from_config()
    if args.seed is not None or args.population is not None:
        spec = SyntheaCohortSpec(
            seed=args.seed if args.seed is not None else spec.seed,
            population=args.population if args.population is not None else spec.population,
            patient_id_prefix=spec.patient_id_prefix,
            output_dir=spec.output_dir,
        )
    summary = write_cohort_artifacts(spec)
    print(json.dumps({"status": "ok", "output_dir": str(spec.output_dir), **summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())