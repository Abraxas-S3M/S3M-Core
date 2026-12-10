"""Orchestrate silent pilot protocol exercise and reproducible engineering report."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.medical.silent_pilot.constants import (
    CASES_FIXTURE_PATH,
    ENGINEERING_OUTPUT_SURFACE,
    HARNESS_VERSION,
    PROTOCOL_PATH,
    SYNTHETIC_ENGINEERING_LABEL,
)
from src.medical.silent_pilot.protocol import load_protocol, protocol_summary
from src.medical.silent_pilot.shadow_evaluator import MedxShadowEvaluator
from src.medical.silent_pilot.synthetic_cases import SilentPilotEvalCase, build_all_eval_cases


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def git_repository_sha(repo_root: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return out.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def aggregate_metrics(
    comparisons: Sequence[Mapping[str, Any]],
    *,
    protocol: Mapping[str, Any],
) -> Dict[str, Any]:
    eligible = [c for c in comparisons if c.get("frozen_input")]
    denom = len(eligible) or 1

    fu_base_num = sum(1 for c in eligible if c.get("follow_up_match_baseline"))
    fu_shadow_num = sum(1 for c in eligible if c.get("follow_up_match_shadow"))

    false_base = sum(1 for c in eligible if c.get("false_review_baseline"))
    false_shadow = sum(1 for c in eligible if c.get("false_review_shadow"))

    abstain_base = sum(
        1 for c in eligible if (c.get("baseline") or {}).get("abstained")
    )
    abstain_shadow = sum(
        1 for c in eligible if (c.get("shadow") or {}).get("abstained")
    )

    cite_valid_b = sum(int(c.get("citation_valid_baseline") or 0) for c in eligible)
    cite_total_b = sum(int(c.get("citation_total_baseline") or 0) for c in eligible)
    cite_valid_s = sum(int(c.get("citation_valid_shadow") or 0) for c in eligible)
    cite_total_s = sum(int(c.get("citation_total_shadow") or 0) for c in eligible)

    amend_ok = sum(
        1
        for c in eligible
        if (c.get("baseline") or {}).get("amendment_timing_ok")
        and (c.get("shadow") or {}).get("amendment_timing_ok")
    )

    unresolved = sum(1 for c in eligible if c.get("unresolved_at_checkpoint"))

    metrics = {
        "expected_follow_up_capture_baseline": {"numerator": fu_base_num, "denominator": denom},
        "expected_follow_up_capture_shadow": {"numerator": fu_shadow_num, "denominator": denom},
        "false_review_items_baseline": {"numerator": false_base, "denominator": denom},
        "false_review_items_shadow": {"numerator": false_shadow, "denominator": denom},
        "abstention_baseline": {"numerator": abstain_base, "denominator": denom},
        "abstention_shadow": {"numerator": abstain_shadow, "denominator": denom},
        "citation_validity_baseline": {
            "numerator": cite_valid_b,
            "denominator": max(cite_total_b, 1),
        },
        "citation_validity_shadow": {
            "numerator": cite_valid_s,
            "denominator": max(cite_total_s, 1),
        },
        "amendment_timing_excluded": {"numerator": amend_ok, "denominator": denom},
        "unresolved_cases": {"numerator": unresolved, "denominator": denom},
    }

    thresholds = (protocol.get("acceptance_thresholds") or {}).get("pending") or {}
    threshold_evaluation = {
        "status": "not_applied_pending_hospital_approval",
        "pending_thresholds": thresholds,
    }

    return {"measurements": metrics, "threshold_evaluation": threshold_evaluation}


class SilentPilotRunner:
    """Runs the full synthetic exercise; outputs stay on engineering surfaces."""

    def __init__(self, *, evaluator: Optional[MedxShadowEvaluator] = None) -> None:
        self._evaluator = evaluator or MedxShadowEvaluator()

    def run_cases(self, cases: Sequence[SilentPilotEvalCase]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for case in cases:
            result = self._evaluator.compare(
                case.frozen,
                reference=case.reference,
                shadow_spec=case.shadow_spec,
            )
            row = result.to_dict()
            row["scenario_tags"] = list(case.scenario_tags)
            out.append(row)
        return out

    def build_report(
        self,
        *,
        repo_root: Path,
        protocol_path: Path = PROTOCOL_PATH,
        cases_fixture_path: Path = CASES_FIXTURE_PATH,
    ) -> Dict[str, Any]:
        protocol = load_protocol(protocol_path)
        cases = build_all_eval_cases()
        comparisons = self.run_cases(cases)
        metrics = aggregate_metrics(comparisons, protocol=protocol)

        command = (
            f"PYTHONPATH={repo_root} {sys.executable} "
            f"scripts/medical/run_medx_silent_pilot_eval.py --report reports/medx_silent_pilot_eval.json"
        )

        return {
            "harness_version": HARNESS_VERSION,
            "synthetic_label": SYNTHETIC_ENGINEERING_LABEL,
            "output_surface": ENGINEERING_OUTPUT_SURFACE,
            "live_clinician_patient_task_surfaces": False,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "repository_sha": git_repository_sha(repo_root),
            "protocol": protocol_summary(protocol),
            "protocol_hashes": {
                protocol_path.name: sha256_file(protocol_path),
                cases_fixture_path.name: sha256_file(cases_fixture_path) if cases_fixture_path.is_file() else None,
            },
            "agenda_awaiting_hospital_owner": protocol.get("agenda_awaiting_hospital_owner"),
            "acceptance_thresholds_status": (protocol.get("acceptance_thresholds") or {}).get("status"),
            "offline_execution_command": command,
            "case_comparisons": comparisons,
            "metrics": metrics,
            "cases_total": len(cases),
            "scenario_coverage": sorted({tag for c in cases for tag in c.scenario_tags}),
        }


def run_silent_pilot_eval(*, repo_root: Optional[Path] = None) -> Dict[str, Any]:
    root = repo_root or Path.cwd()
    return SilentPilotRunner().build_report(repo_root=root)


def summarize_report(report: Mapping[str, Any]) -> str:
    m = ((report.get("metrics") or {}).get("measurements") or {})
    fu = m.get("expected_follow_up_capture_shadow") or {}
    lines = [
        "MEDX imaging follow-up silent pilot (synthetic engineering evidence)",
        f"label={report.get('synthetic_label')} protocol={report.get('protocol')}",
        f"shadow_follow_up_capture={fu.get('numerator')}/{fu.get('denominator')}",
        f"scenarios={report.get('scenario_coverage')}",
        f"thresholds={report.get('acceptance_thresholds_status')}",
    ]
    return "\n".join(lines)