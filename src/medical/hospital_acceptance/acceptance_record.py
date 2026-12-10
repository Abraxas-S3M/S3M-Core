"""Versioned hospital acceptance record artifact (prompt 50)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.admission import admission_summary
from src.medical.hospital_acceptance.constants import (
    ACCEPTANCE_RECORD_SCHEMA,
    HOSPITAL_ACCEPTANCE_LABEL,
    MEDX_ACCEPTANCE_BASELINE_REF,
    PROMPT_SCOPE,
)
from src.medical.hospital_acceptance.scope_guard import medx_scope_diff
from src.medical.hospital_acceptance.store_layout import HospitalAcceptanceLayout
from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION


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
            ["git", "rev-parse", MEDX_ACCEPTANCE_BASELINE_REF],
            cwd=_repo_root(),
            text=True,
        )
        return out.strip()
    except Exception:
        return MEDX_ACCEPTANCE_BASELINE_REF


def build_acceptance_record(
    rehearsal: Dict[str, Any],
    *,
    layout: HospitalAcceptanceLayout,
    pytest_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    baseline = _resolve_baseline()
    scope = medx_scope_diff(baseline_ref=baseline)
    checks = rehearsal.get("verified_checks") or []
    failed = [c for c in checks if not c.get("passed")]
    unverified = rehearsal.get("behaviors_unverified") or _default_unverified()
    record = {
        "acceptance_record_schema": ACCEPTANCE_RECORD_SCHEMA,
        "synthetic_label": HOSPITAL_ACCEPTANCE_LABEL,
        "release_classification": "synthetic_integration_rehearsal",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git": {
            "commit": _git_commit(),
            "baseline_before_prompts_41_50": baseline,
            "medx_scope_diff": scope,
        },
        "setup_commands": {
            "launch": (
                "PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py "
                "--run-id hospital-acceptance hospital-acceptance"
            ),
            "verify": (
                "PYTHONPATH=. python3 -m pytest -q "
                "tests/medical/test_hospital_acceptance_rehearsal.py "
                "tests/medical/test_hospital_acceptance_workbench_bridge.py "
                "tests/medical/test_hospital_launch.py"
            ),
            "legacy_pilot_unchanged": (
                "PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py run --run-id local"
            ),
        },
        "demo_url": "http://127.0.0.1:8765/medx-hospital-ehr/",
        "standalone_medx_demo_url": "http://127.0.0.1:8765/medx-demo/",
        "operator_runbook": "docs/medical/MEDX_HOSPITAL_ACCEPTANCE_RUNBOOK.md",
        "acceptance_report_path": str(layout.acceptance_record),
        "site_profiles": rehearsal.get("site_profiles"),
        "interface_inventory": rehearsal.get("interface_inventory"),
        "data_flow_inventory": rehearsal.get("data_flow_inventory"),
        "verified_behaviors": [c for c in checks if c.get("passed")],
        "failed_checks": failed,
        "behaviors_unverified": unverified,
        "recovery_measurements": rehearsal.get("recovery_measurements"),
        "silent_pilot": rehearsal.get("silent_pilot"),
        "hospital_partner_decisions_required": _partner_decisions(),
        "real_pilot_external_requirements": _real_pilot_requirements(),
        "prompt_coverage": PROMPT_SCOPE,
        "pytest_hospital_acceptance": pytest_result,
        "persistence_schema_version": CURRENT_SCHEMA_VERSION,
        "model_admission": admission_summary(),
        "browser_evidence": rehearsal.get("browser_evidence"),
    }
    layout.acceptance_record.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    return record


def _default_unverified() -> List[Dict[str, str]]:
    return [
        {
            "behavior": "Live SMART on FHIR OAuth with hospital IdP",
            "reason": "fixture launch token only in this rehearsal",
        },
        {
            "behavior": "Production break-glass and legal record retention",
            "reason": "synthetic SQLite stores only",
        },
        {
            "behavior": "Clinical safety case sign-off",
            "reason": "engineering staging — not clinically validated",
        },
    ]


def _partner_decisions() -> List[Dict[str, str]]:
    return [
        {
            "decision": "Approve trusted source adapter mapping per site",
            "owner": "Hospital interface team + security",
        },
        {
            "decision": "Authorize MPI upstream id binding policy for cross-site handoff",
            "owner": "Health information management",
        },
        {
            "decision": "Accept scoped export schema for referrals",
            "owner": "Clinical governance",
        },
        {
            "decision": "Schedule silent-pilot clinical review of amendment reopen rules",
            "owner": "Radiology quality committee",
        },
    ]


def _real_pilot_requirements() -> Dict[str, List[str]]:
    return {
        "external_approvals": [
            "Institutional privacy/DUA",
            "IRB or QI determination for workflow evaluation",
            "Interface security review for FHIR read connector",
            "Model hazard analysis if inference_enabled",
        ],
        "interfaces": [
            "SMART on FHIR launch with production client ids (vault-bound)",
            "Hospital FHIR R4 read API or authorized bundle push",
            "Receiving site handoff endpoint or secure file exchange",
        ],
        "clinical_validation_evidence": [
            "Clinician usability study on obligation reopen after amendment",
            "Silent-pilot chart review against production-deidentified samples",
            "Provenance audit of export citations vs source charts",
        ],
    }


def run_targeted_pytest() -> Dict[str, Any]:
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "tests/medical/test_hospital_acceptance_rehearsal.py",
        "tests/medical/test_hospital_acceptance_workbench_bridge.py",
        "tests/medical/test_hospital_launch.py",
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