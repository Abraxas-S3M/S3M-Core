#!/usr/bin/env python3
"""Run synthetic site terminology mapping acceptance checks."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    from src.medical.fhir.terminology.fixtures import catalog_summary
    from src.medical.fhir.terminology.service import SiteTerminologyMappingService
    from src.medical.fhir.terminology.store import clear_terminology_store_singleton

    clear_terminology_store_singleton()
    svc = SiteTerminologyMappingService()
    registered = svc.bootstrap_registry()
    summary = {
        "synthetic_label": "SYNTHETIC_SITE_TERMINOLOGY_ACCEPTANCE",
        "releases_registered": len(registered),
        "digests": catalog_summary(),
        "active_release_id": svc.active_release().release_id if svc.active_release() else None,
    }
    print(json.dumps(summary, indent=2))

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/medical/test_site_terminology_mapping.py", "-q"],
        cwd=str(ROOT),
        env={**dict(**{k: v for k, v in __import__("os").environ.items()}), "PYTHONPATH": str(ROOT)},
    )
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())