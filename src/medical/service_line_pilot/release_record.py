"""Versioned service-line release record (prompt 59)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.admission import admission_summary
from src.medical.hospital_acceptance.scope_guard import medx_scope_diff
from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION
from src.medical.service_line_pilot.constants import (
    MEDX_SERVICE_LINE_BASELINE_REF,
    PROMPT_SCOPE,
    RELEASE_RECORD_SCHEMA,
    SERVICE_LINE_LABEL,
    SCENARIO_CONNECTED,
)
from src.medical.service_line_pilot.store_layout import ServiceLinePilotLayout


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _git_commit() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=_repo_root(), text=True)
        return out.strip()
    except Exception:
        return "unknown"


def _resolve_baseline() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", MEDX_SERVICE_LINE_BASELINE_REF],
            cwd=_repo_root(),
            text=True,
        )
        return out.strip()
    except Exception:
        return MEDX_SERVICE_LINE_BASELINE_REF


def build_release_record(
    rehearsal: Dict[str, Any],
    *,
    layout: ServiceLinePilotLayout,
    scenario: str,
    pytest_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    baseline = _resolve_baseline()
    scope = medx_scope_diff(baseline_ref=baseline)
    checks = rehearsal.get("verified_checks") or []
    record = {
        "release_record_schema": RELEASE_RECORD_SCHEMA,
        "synthetic_label": SERVICE_LINE_LABEL,
        "scenario": scenario,
        "release_classification": "synthetic_service_line_pilot_rehearsal",
        "engineering_outcomes_only": True,
        "clinical_outcome_claims": "none — synthetic fixtures only",
        "external_interface_approvals": "none — local simulated EHR and fixture FHIR only",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git": {
            "commit": _git_commit(),
            "baseline_before_prompts_51_59": baseline,
            "medx_scope_diff": scope,
        },
        "approved_site_policy_versions": rehearsal.get("approved_site_policy_versions"),
        "package_and_fixture_digests": rehearsal.get("package_verification"),
        "run_commands": {
            "reset": (
                "PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py "
                f"--run-id hospital-acceptance hospital-acceptance --scenario {SCENARIO_CONNECTED} --reset-only"
            ),
            "rehearsal": (
                "PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py "
                f"--run-id hospital-acceptance hospital-acceptance --scenario {SCENARIO_CONNECTED}"
            ),
            "verify": (
                "PYTHONPATH=. python3 -m pytest -q "
                "tests/medical/test_service_line_pilot_rehearsal.py"
            ),
            "legacy_hospital_acceptance_41_50": (
                "PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py "
                "--run-id hospital-acceptance hospital-acceptance"
            ),
        },
        "demo_urls": (rehearsal.get("browser_evidence") or {}).get("demo_urls"),
        "operator_runbook": "docs/medical/MEDX_SERVICE_LINE_PILOT_RUNBOOK.md",
        "release_report_path": str(layout.release_record),
        "verified_workflows": rehearsal.get("verified_workflows"),
        "observed_defects": rehearsal.get("observed_defects") or [],
        "open_hospital_decisions": _hospital_decisions(),
        "verified_checks": checks,
        "failed_checks": [c for c in checks if not c.get("passed")],
        "prompt_coverage": PROMPT_SCOPE,
        "pytest_service_line": pytest_result,
        "persistence_schema_version": CURRENT_SCHEMA_VERSION,
        "model_admission": admission_summary(),
        "operational_scorecard_path": str(layout.operational_scorecard),
    }
    layout.release_record.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    return record


def _hospital_decisions() -> List[Dict[str, str]]:
    return [
        {
            "decision": "Authorize service-line referral workflow for imaging follow-up",
            "owner": "Clinical operations + HIM",
        },
        {
            "decision": "Approve bilingual patient companion wording for obligation-linked requests",
            "owner": "Patient experience",
        },
        {
            "decision": "Accept shift-coverage transfer policy for accountable owner changes",
            "owner": "Medical staff governance",
        },
    ]


def run_targeted_pytest() -> Dict[str, Any]:
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "tests/medical/test_service_line_pilot_rehearsal.py",
    ]
    env = dict(os.environ)
    env.setdefault("PYTHONPATH", str(_repo_root()))
    proc = subprocess.run(cmd, cwd=_repo_root(), env=env, capture_output=True, text=True)
    tail = (proc.stdout or "").strip().splitlines()
    return {
        "command": " ".join(cmd),
        "exit_code": proc.returncode,
        "passed": proc.returncode == 0,
        "summary_line": tail[-1] if tail else "",
    }