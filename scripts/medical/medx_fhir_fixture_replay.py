#!/usr/bin/env python3
"""Replay one MEDX-local FHIR fixture page for source discrepancy investigation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.fhir.fixture_service import (
    FixtureServiceError,
    LocalFixtureFhirService,
    fixture_replay_summary,
)
from src.medical.fhir.staging_config import apply_pilot_database_env, resolve_fixture_bearer_token


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay MEDX local FHIR fixture page (synthetic only).")
    parser.add_argument("--page-id", required=True, help="Catalog page_id to replay")
    parser.add_argument(
        "--compare-digest",
        action="store_true",
        default=True,
        help="Emit page metadata and bundle digest only (default; no clinical payload on stdout)",
    )
    parser.add_argument("--apply-pilot-paths", action="store_true", help="Set pilot SQLite env paths before replay")
    args = parser.parse_args()
    if args.apply_pilot_paths:
        apply_pilot_database_env(force=False)
    service = LocalFixtureFhirService.from_config()
    auth = f"Bearer {resolve_fixture_bearer_token()}"
    try:
        service.ensure_authorized(auth)
        out = fixture_replay_summary(service, args.page_id)
    except FixtureServiceError as exc:
        print(json.dumps({"error": exc.code, "status": exc.status}, indent=2))
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())