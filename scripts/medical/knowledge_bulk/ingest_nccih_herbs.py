#!/usr/bin/env python3
"""Operator ingest — NCCIH Herbs at a Glance summary JSON into knowledge_bulk."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_DEST = _REPO / "data" / "medical" / "knowledge_bulk" / "nccih_herbs_at_a_glance"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("records_json", type=Path, help="Operator-curated JSON list of herb summaries")
    parser.add_argument("--dest", type=Path, default=_DEFAULT_DEST)
    args = parser.parse_args()
    raw = args.records_json.read_bytes()
    args.dest.mkdir(parents=True, exist_ok=True)
    out = args.dest / "herbs.json"
    out.write_bytes(raw)
    manifest = {
        "source_id": "nccih_herbs_at_a_glance",
        "files": {"herbs.json": sha256_bytes(raw)},
        "licence": "Public domain (US Government)",
    }
    (args.dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()