#!/usr/bin/env python3
"""Regenerate configs/medical/medx_pypi_license_cache.yaml from an installed venv (operator tool)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO / "configs" / "medical" / "medx_pypi_license_cache.yaml"


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh MEDX wheel licence cache via pip-licenses")
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    args = parser.parse_args()
    proc = subprocess.run(
        [sys.executable, "-m", "piplicenses", "--format=json", "--with-license-file"],
        check=True,
        capture_output=True,
        text=True,
    )
    rows = json.loads(proc.stdout)
    packages: dict[str, list[str]] = {}
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = row.get("Name")
            version = row.get("Version")
            lic = row.get("License")
            if not name or not version:
                continue
            key = f"{name}=={version}"
            packages[key] = [str(lic or "UNKNOWN")]
    doc = {
        "version": 1,
        "description": "Offline licence hints for SBOM enrichment when PyPI omits metadata.",
        "packages": packages,
    }
    Path(args.output).write_text(yaml.safe_dump(doc, sort_keys=True), encoding="utf-8")
    print(f"wrote {len(packages)} entries to {args.output}")


if __name__ == "__main__":
    main()
