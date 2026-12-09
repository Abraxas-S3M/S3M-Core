#!/usr/bin/env python3
"""Launch isolated MEDX synthetic workflow demo (uvicorn)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run synthetic MEDX workflow demo server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--db",
        required=True,
        help="SQLite path for workflow persistence (sets S3M_MEDX_DEMO_DB).",
    )
    args = parser.parse_args()
    demo_db = Path(args.db).expanduser().resolve()
    os.environ["S3M_MEDX_DEMO_DB"] = str(demo_db)
    os.environ.setdefault(
        "MEDX_WORKFLOW_DB_PATH",
        str(demo_db.parent / "medx_change_brief.sqlite3"),
    )
    os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
    os.environ["S3M_MEDX_API_ENABLED"] = "true"

    import uvicorn

    uvicorn.run(
        "src.medical.workflow.demo_app:create_medx_demo_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())