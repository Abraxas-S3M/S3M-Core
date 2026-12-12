#!/usr/bin/env python3
"""Enrich CycloneDX SBOM components with PyPI licence metadata (MX-39 CI step)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_CACHE = REPO / "configs" / "medical" / "medx_pypi_license_cache.yaml"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sbom", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--cache", default=str(DEFAULT_CACHE))
    parser.add_argument("--offline-only", action="store_true")
    args = parser.parse_args()
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from src.medical.supply_chain.pypi_licenses import enrich_sbom_file

    enrich_sbom_file(
        args.sbom,
        args.output,
        cache_path=args.cache if Path(args.cache).exists() else None,
        offline_only=args.offline_only,
    )
    print(f"enriched SBOM written to {args.output}")


if __name__ == "__main__":
    main()
