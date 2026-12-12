#!/usr/bin/env python3
"""Operator ingest — EMA HMPC herbal monograph metadata JSON into knowledge_bulk."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_DEST = _REPO / "data" / "medical" / "knowledge_bulk" / "ema_hmpc"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("monographs_json", type=Path)
    parser.add_argument("--dest", type=Path, default=_DEFAULT_DEST)
    args = parser.parse_args()
    raw = args.monographs_json.read_bytes()
    args.dest.mkdir(parents=True, exist_ok=True)
    out = args.dest / "monographs.json"
    out.write_bytes(raw)
    manifest = {
        "source_id": "ema_hmpc",
        "files": {"monographs.json": sha256_bytes(raw)},
        "licence": "EMA website reuse with attribution",
    }
    (args.dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()