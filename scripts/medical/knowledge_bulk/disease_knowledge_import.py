#!/usr/bin/env python3
"""Operator import for HPO/Mondo/Orphanet bulk drops into data/medical/knowledge_bulk/ (gitignored)."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from src.medical.disease_knowledge.build_store import build_from_slice

_REPO = Path(__file__).resolve().parents[3]
_BULK_ROOT = _REPO / "data" / "medical" / "knowledge_bulk" / "disease_knowledge"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(slice_dir: Path, *, manifest_path: Path) -> None:
    entries = []
    for path in sorted(slice_dir.rglob("*")):
        if path.is_file():
            entries.append({"path": str(path.relative_to(slice_dir)), "sha256": _sha256_file(path)})
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps({"files": entries}, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Import disease knowledge bulk slice (MX-52)")
    parser.add_argument("--slice-dir", type=Path, default=_REPO / "fixtures/medical/disease_knowledge/slice")
    parser.add_argument("--db", type=Path, default=_REPO / "data/medical/disease_knowledge/store.db")
    args = parser.parse_args()
    dest = _BULK_ROOT / "latest"
    dest.mkdir(parents=True, exist_ok=True)
    write_manifest(args.slice_dir, manifest_path=dest / "manifest.json")
    build_from_slice(slice_dir=args.slice_dir)
    print(f"store ready at {args.db}; manifest under {dest / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())