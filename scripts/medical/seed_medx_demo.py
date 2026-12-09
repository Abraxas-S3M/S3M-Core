#!/usr/bin/env python3
"""Seed or reset the synthetic MEDX workflow SQLite demo database."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.workflow.seed_demo import reset_demo_database, seed_demo_workflow  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed synthetic MEDX workflow demo data.")
    parser.add_argument(
        "--db",
        required=True,
        help="Explicit SQLite database path (exported via S3M_MEDX_DEMO_DB for the server).",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete existing database file before seeding.",
    )
    args = parser.parse_args()
    db = Path(args.db).expanduser().resolve()
    if args.reset and db.exists():
        reset_demo_database(db_path=db)
    summary = seed_demo_workflow(db_path=db)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())