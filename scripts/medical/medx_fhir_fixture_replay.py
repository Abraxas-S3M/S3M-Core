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

from src.medical.fhir.fixture_service import FixtureServiceError, LocalFixtureFhirService
from src.medical.fhir.staging_config import apply_pilot_database_env, resolve_fixture_bearer_token
from src.medical.fhir.store import content_digest


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay MEDX local FHIR fixture page (synthetic only).")
    parser.add_argument("--page-id", required=True, help="Catalog page_id to replay")
    parser.add_argument("--compare-digest", action="store_true", help="Print bundle digest only (no envelope body)")
    parser.add_argument("--apply-pilot-paths", action="store_true", help="Set pilot SQLite env paths before replay")
    args = parser.parse_args()
    if args.apply_pilot_paths:
        apply_pilot_database_env(force=False)
    service = LocalFixtureFhirService.from_config()
    auth = f"Bearer {resolve_fixture_bearer_token()}"
    try:
        payload = service.replay_page(args.page_id, authorization_header=auth)
    except FixtureServiceError as exc:
        print(json.dumps({"error": exc.code, "status": exc.status}, indent=2))
        return 1
    envelope = payload.get("envelope") or {}
    bundle = envelope.get("bundle") or {}
    digest = content_digest(bundle if isinstance(bundle, dict) else {})
    if args.compare_digest:
        out = {
            "page_id": payload.get("page_id"),
            "trusted_source_id": payload.get("trusted_source_id"),
            "import_idempotency_key": envelope.get("import_idempotency_key"),
            "bundle_digest": digest,
        }
    else:
        out = {
            "page_id": payload.get("page_id"),
            "sequence": payload.get("sequence"),
            "trusted_source_id": payload.get("trusted_source_id"),
            "bundle_digest": digest,
            "envelope": envelope,
        }
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())