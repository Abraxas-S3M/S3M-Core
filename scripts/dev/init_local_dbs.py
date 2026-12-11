#!/usr/bin/env python3
"""Recreate empty S3M (non-MEDX) SQLite schemas for local development runs.

Runtime database files are gitignored; run this after clone to ensure default paths exist.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def main() -> int:
    """Initialize tactical GUI, watchlist, and edge knowledge-graph stores."""
    from src.apps.intel.watchlists import WatchlistStore
    from src.edge_compute.data_generation import KnowledgeGraphStore
    from src.persistence.operational_store import OperationalStore, TABLE_PRIMARY_KEYS

    operational_path = _REPO_ROOT / "data" / "s3m_operational.db"
    watchlist_path = _REPO_ROOT / "data" / "intel" / "watchlists.db"
    knowledge_path = _REPO_ROOT / "data" / "edge" / "knowledge.db"

    store = OperationalStore(operational_path)
    for table in TABLE_PRIMARY_KEYS:
        store._ensure_table(table)
    store.close()

    WatchlistStore(db_path=str(watchlist_path))
    KnowledgeGraphStore(str(knowledge_path))

    print(f"Initialized empty schemas:\n  {operational_path}\n  {watchlist_path}\n  {knowledge_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
