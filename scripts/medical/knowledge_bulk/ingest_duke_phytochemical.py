#!/usr/bin/env python3
"""Operator bulk ingest — Dr. Duke phytochemical/ethnobotanical CSV into data/medical/knowledge_bulk/."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_DEST = _REPO / "data" / "medical" / "knowledge_bulk" / "duke_phytochemical"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest Dr. Duke bulk CSV with SHA-256 manifest (operator).")
    parser.add_argument("csv_path", type=Path, help="Path to Ag Data Commons CSV export")
    parser.add_argument("--dest", type=Path, default=_DEFAULT_DEST)
    args = parser.parse_args()
    if not args.csv_path.is_file():
        raise SystemExit(f"missing file: {args.csv_path}")
    args.dest.mkdir(parents=True, exist_ok=True)
    target = args.dest / args.csv_path.name
    shutil.copy2(args.csv_path, target)
    manifest = {
        "source_id": "duke_phytochemical",
        "files": {target.name: sha256_file(target)},
        "licence": "CC0 1.0",
    }
    (args.dest / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"ingested {target} manifest written")


if __name__ == "__main__":
    main()