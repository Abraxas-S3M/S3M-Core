#!/usr/bin/env python3
"""Run synthetic genomic reinterpretation watch acceptance and print fixture hashes."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.medical.genomics.evidence_foundation.fixtures import fixture_catalog
from src.medical.genomics.evidence_foundation.mappings import registry_bytes_sha256
from src.medical.genomics.seed import seed_genomics_demo_case
from src.medical.genomics.watch_service import GenomicReinterpretationWatchService
from src.medical.genomics import store as genomics_store
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema, reset_connection_cache
from src.medical.workflow.seed_demo import reset_demo_database


def main() -> int:
    fd, db_path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
    os.environ["S3M_MEDX_DEMO_DB"] = db_path
    reset_connection_cache()
    reset_demo_database(db_path=Path(db_path))
    migrate_schema()
    seed_genomics_demo_case(get_medx_workflow_connection())

    watch = GenomicReinterpretationWatchService()
    results = {
        "fixture_file_sha256": fixture_catalog(),
        "verified_mappings_registry_sha256": registry_bytes_sha256(),
        "steps": [],
    }

    def step(name: str, fixture: str) -> dict:
        out = watch.ingest_release_fixture(fixture)
        results["steps"].append({"name": name, "fixture": fixture, "status": out["status"]})
        return out

    step("baseline", "release_v1_baseline.json")
    step("meaningful_update", "release_v2_pah_reclass.json")
    step("unchanged_reissue", "release_v2_unchanged_reissue.json")
    step("withdrawal", "release_fbn1_withdrawal.json")
    step("conflict", "release_pah_conflict.json")
    step("ambiguous_mapping", "release_unmapped_braf.json")
    dup = step("repeated_baseline", "release_v1_baseline.json")
    step("delayed_delivery", "release_v2_delayed_receipt.json")

    conn = get_medx_workflow_connection()
    open_items = conn.execute(
        "SELECT COUNT(*) AS c FROM medx_genomics_review_item WHERE status = 'open'"
    ).fetchone()
    results["acceptance"] = {
        "duplicate_receipt_on_repeat": dup["status"] == "duplicate_receipt",
        "open_genetics_review_items": int(open_items["c"]),
        "launch_command": "PYTHONPATH=. python3 -m pytest tests/medical/test_genomic_reinterpretation_watch.py -q",
    }
    print(json.dumps(results, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())