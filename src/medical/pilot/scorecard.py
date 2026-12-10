"""Measured readiness scorecard for MEDX pilot rehearsal (Prompt 27)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.admission import admission_summary
from src.medical.pilot.constants import PILOT_SYNTHETIC_LABEL, PROMPT_SCOPE
from src.medical.pilot.store_layout import PilotStoreLayout
from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _git_commit() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=_repo_root(), text=True)
        return out.strip()
    except Exception:
        return "unknown"


def _run_pytest_medical() -> Dict[str, Any]:
    cmd = [sys.executable, "-m", "pytest", "-q", "tests/medical"]
    env = dict(os.environ)
    env.setdefault("PYTHONPATH", str(_repo_root()))
    proc = subprocess.run(cmd, cwd=_repo_root(), env=env, capture_output=True, text=True)
    passed = proc.returncode == 0
    tail = (proc.stdout or "").strip().splitlines()
    summary = tail[-1] if tail else ""
    return {
        "command": " ".join(cmd),
        "exit_code": proc.returncode,
        "passed": passed,
        "summary_line": summary,
        "stderr_tail": (proc.stderr or "")[-500:],
    }


@dataclass
class ReadinessScorecardBuilder:
    layout: PilotStoreLayout

    def build_from_rehearsal(self, rehearsal: Dict[str, Any], *, run_pytest: bool = True) -> Dict[str, Any]:
        pytest_medical = _run_pytest_medical() if run_pytest else {
            "command": "PYTHONPATH=. python3 -m pytest -q tests/medical",
            "skipped": True,
            "passed": None,
            "summary_line": "not run (run_pytest=False)",
        }
        admission = admission_summary()
        resilience = rehearsal.get("resilience") or {}
        checks: List[Dict[str, Any]] = resilience.get("checks") or []
        observed = [
            {
                "id": c["check_id"],
                "passed": c["passed"],
                "observed": c.get("observed"),
                "planned_work": c.get("planned_work"),
            }
            for c in checks
        ]
        scorecard = {
            "synthetic_label": PILOT_SYNTHETIC_LABEL,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "git_commit": _git_commit(),
            "prompt_coverage": PROMPT_SCOPE,
            "commands": {
                "launch_demo": "PYTHONPATH=. python3 scripts/medical/run_medx_demo.py --db data/medx_pilot_rehearsal/local/demo.sqlite3",
                "pilot_rehearsal": "PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py run",
                "pilot_reset": "PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py reset",
                "medx_tests": "PYTHONPATH=. python3 -m pytest -q tests/medical",
            },
            "pytest_medical": pytest_medical,
            "demo_checks": {
                "browser_walkthrough": "planned — open http://127.0.0.1:8765/medx-demo/ after run_medx_demo.py",
                "integrated_api": "observed via tests/medical/test_pilot_rehearsal.py",
            },
            "migrations_tested": {
                "medx_persistence_schema": CURRENT_SCHEMA_VERSION,
                "recovery_probe": next((c for c in checks if c.get("check_id") == "migration_recovery"), None),
            },
            "fixture_only_integrations": [
                "MedGemma / CellGemma inference (admission.inference_enabled=false)",
                "OHIF / MONAI imaging connectors (synthetic SVG fixtures only)",
                "cBioPortal / OHDSI Atlas research feeds (fixture aggregates)",
                "Hospital IAM / SMART on FHIR (fixture principals only)",
            ],
            "model_validation_status": admission,
            "clinical_validation_status": {
                "clinically_validated": False,
                "deployment_authorized": False,
                "note": "Engineering synthetic rehearsal only",
            },
            "operational_resilience": observed,
            "staging_operator_rehearsal": rehearsal.get("staging_operator_rehearsal"),
            "resilience_passed": resilience.get("passed"),
            "resilience_failed": resilience.get("failed"),
            "staging_operator_failed": (rehearsal.get("staging_operator_rehearsal") or {}).get("failed"),
            "tracks_summary": rehearsal.get("tracks"),
            "known_gaps_hospital_pilot": self.hospital_pilot_gaps(rehearsal),
        }
        self.layout.scorecard_file.write_text(json.dumps(scorecard, indent=2, sort_keys=True), encoding="utf-8")
        return scorecard

    def hospital_pilot_gaps(self, rehearsal: Dict[str, Any]) -> List[Dict[str, str]]:
        gaps = [
            {
                "gap": "Real PHI intake and break-glass auditing",
                "status": "planned",
                "evidence_required": "Hospital DUA + production audit sink integration tests",
            },
            {
                "gap": "Licensed model weights and clinical evaluation",
                "status": "planned",
                "evidence_required": "MedGemma admission manifest with inference_enabled after hazard analysis",
            },
            {
                "gap": "SMART on FHIR patient companion channel",
                "status": "fixture_only",
                "evidence_required": "Patient-facing OAuth conformance + penetration test report",
            },
            {
                "gap": "Live genomics curator feeds",
                "status": "fixture_only",
                "evidence_required": "Signed civic/ClinVar connector contract with replay fixtures from hospital lab",
            },
            {
                "gap": "Multi-site research governance",
                "status": "partial_synthetic",
                "evidence_required": "IRB-approved cohort exports + site policy engine beyond SQLite fixtures",
            },
        ]
        if not (rehearsal.get("resilience") or {}).get("failed", 0) == 0:
            gaps.insert(
                0,
                {
                    "gap": "Operational resilience checks",
                    "status": "observed_failures",
                    "evidence_required": "Re-run scripts/medical/medx_pilot_rehearsal.py run and attach scorecard",
                },
            )
        staging_failed = (rehearsal.get("staging_operator_rehearsal") or {}).get("failed") or 0
        if staging_failed:
            gaps.insert(
                0,
                {
                    "gap": "MEDX hospital staging operator rehearsal",
                    "status": "observed_failures",
                    "evidence_required": "Re-run scripts/medical/medx_staging_operator_rehearsal.py run --write-scorecard",
                },
            )
        return gaps

    def attach_staging_operator_drill(
        self, drill: Dict[str, Any], *, rehearsal_checkpoint: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Merge staging operator outcomes into readiness_scorecard.json."""
        rehearsal = dict(rehearsal_checkpoint or {})
        if self.layout.checkpoint_file.is_file() and not rehearsal:
            rehearsal = json.loads(self.layout.checkpoint_file.read_text(encoding="utf-8"))
        rehearsal["staging_operator_rehearsal"] = drill
        card = self.build_from_rehearsal(rehearsal, run_pytest=False)
        return card