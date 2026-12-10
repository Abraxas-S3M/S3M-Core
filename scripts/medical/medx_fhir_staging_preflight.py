#!/usr/bin/env python3
"""Read-only MEDX FHIR staging site conformance — contract vs fixture simulator."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.fhir.fixture_service import LocalFixtureFhirService
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.fhir.staging_config import apply_pilot_database_env, load_fhir_staging_local_config
from src.medical.fhir.staging_preflight import run_staging_preflight


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX FHIR staging site preflight (read-only).")
    parser.add_argument("--apply-pilot-paths", action="store_true", help="Pin pilot SQLite env paths")
    parser.add_argument("--no-persist", action="store_true", help="Do not write conformance to checkpoint DB")
    parser.add_argument("--config-json", default="", help="Optional override staging config JSON file path")
    args = parser.parse_args()
    if args.apply_pilot_paths:
        apply_pilot_database_env(force=False)
    cfg = load_fhir_staging_local_config()
    if args.config_json:
        cfg = json.loads(Path(args.config_json).read_text(encoding="utf-8"))
    fixture = LocalFixtureFhirService.from_config(cfg)
    checkpoint = None if args.no_persist else MedxFhirStagingCheckpointStore()
    result = run_staging_preflight(
        config=cfg,
        fixture_service=fixture,
        checkpoint_store=checkpoint,
        persist=not args.no_persist,
    )
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.status == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())