#!/usr/bin/env python3
"""Run the cross-feature MEDX verification checkpoint for demo06 (synthetic only)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.synthetic_case.verification import MedxCrossFeatureVerification


def _configure_temp_dbs(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("S3M_MEDX_WORKFLOW_ENABLED", "true")
    os.environ.setdefault("S3M_MEDX_API_ENABLED", "true")
    os.environ["S3M_MEDX_PROFILE_DB"] = str(root / "profile.db")
    os.environ["S3M_MEDX_FHIR_INTAKE_DB"] = str(root / "fhir_intake.db")
    os.environ["S3M_MEDX_FOLLOW_UP_DB"] = str(root / "follow_up.db")
    os.environ["S3M_MEDX_CASE_DB"] = str(root / "case.db")
    os.environ["MEDX_DB_PATH"] = str(root / "persistence.db")
    os.environ["MEDX_WORKFLOW_DB_PATH"] = str(root / "change_brief.db")
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX cross-feature verification checkpoint")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON report")
    parser.add_argument(
        "--use-configured-dbs",
        action="store_true",
        help="Use S3M_MEDX_* / MEDX_DB_PATH from the environment instead of isolated temp files",
    )
    args = parser.parse_args()

    if not args.use_configured_dbs:
        with tempfile.TemporaryDirectory(prefix="medx-verify-") as tmp:
            _configure_temp_dbs(Path(tmp))
            report = MedxCrossFeatureVerification().run()
            return _emit(report, json_mode=args.json)

    report = MedxCrossFeatureVerification().run()
    return _emit(report, json_mode=args.json)


def _emit(report, *, json_mode: bool) -> int:
    if json_mode:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        print(f"HEAD: {report.repo['head']}")
        print(f"Working tree: {report.repo['working_tree']}")
        print(f"Reviewed reference: {report.repo['reviewed_reference_commit']}")
        for step in report.steps:
            mark = "PASS" if step.ok else "FAIL"
            print(f"  [{mark}] {step.name}")
        print(f"Overall: {'PASS' if report.passed else 'FAIL'}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())