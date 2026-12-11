#!/usr/bin/env python3
"""Emit CycloneDX-style SBOM JSON for MEDX upstream acquisition manifest v2 (MX-04).

Offline catalog metadata only; does not clone or execute upstream repositories.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.acquisition.upstream_manifest_v2 import cyclonedx_bom  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX upstream acquisition v2 SBOM (catalog metadata only).")
    parser.add_argument(
        "--output",
        "-o",
        default="reports/medx_upstream_sbom_v2.json",
        help="Write CycloneDX JSON report path",
    )
    args = parser.parse_args()

    bom = cyclonedx_bom()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(bom, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"written": str(out), "component_count": len(bom.get("components") or [])}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
