#!/usr/bin/env python3
"""Manual live smoke for MEDX knowledge connectors — requires network and env credentials."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.knowledge.service import KnowledgeService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Live MEDX knowledge connector smoke (operator-only).")
    parser.add_argument("--source", default="pubmed")
    parser.add_argument("--query", default="diabetes")
    args = parser.parse_args()
    if os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") != "1":
        print("Set S3M_MEDX_KNOWLEDGE_LIVE=1 to acknowledge outbound public knowledge fetch.", file=sys.stderr)
        return 2
    svc = KnowledgeService()
    result = svc.search(args.source, args.query)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())