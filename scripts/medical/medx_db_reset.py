#!/usr/bin/env python3
"""Reset local MEDX workflow SQLite state (synthetic lab only; no remote calls)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset MEDX workflow persistence database.")
    parser.add_argument(
        "--db",
        default=os.environ.get("MEDX_DB_PATH", "data/medx_workflow.db"),
        help="SQLite path (default: MEDX_DB_PATH or data/medx_workflow.db)",
    )
    parser.add_argument(
        "--unlink",
        action="store_true",
        help="Delete the database file instead of truncating tables",
    )
    args = parser.parse_args()
    path = Path(args.db)
    clear_medx_store_singleton()
    if args.unlink:
        path.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            Path(f"{path}{suffix}").unlink(missing_ok=True)
        print(f"removed {path}")
        return 0
    store = MedxPersistenceStore(path)
    store.reset_all()
    print(f"truncated tables in {path} (schema v{store.schema_version()})")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())