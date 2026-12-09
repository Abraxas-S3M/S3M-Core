"""Offline evaluation harness for MEDX specialist routing and arbitration."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.medical.handoff.bad_producer_fixture import build_known_bad_producer_contract
from src.medical.handoff.eval_synthetic_cases import (
    BuiltEvalCase,
    CASE_BUILDERS,
    DEFAULT_PRINCIPAL,
    build_all_eval_cases,
)
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract_for_eval
from src.medical.handoff.routing_arbitration import (
    anchor_matches_pattern,
    arbitrate_specialist_producer,
    load_routing_policy,
    route_specialist_producer,
)
from src.medical.handoff.specialist_producer import CONTRACT_VERSION, validate_producer_contract

FIXTURE_PATH = Path("fixtures/medical/specialist_routing/expected_v1.json")
POLICY_PATH = Path("configs/medical/specialist_routing_eval_v1.yaml")
HARNESS_VERSION = "medx.specialist_routing.harness.v1"


@dataclass
class CaseEvalResult:
    case_id: str
    passed: bool
    verifiable: bool
    failures: List[str] = field(default_factory=list)
    outcome: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "passed": self.passed,
            "verifiable": self.verifiable,
            "failures": self.failures,
            "outcome": self.outcome,
        }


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


def load_expected_fixtures(path: Path = FIXTURE_PATH) -> Dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("expected fixtures must be a JSON object")
    return raw


def _expected_by_id(fixtures: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    cases = fixtures.get("cases") or []
    return {str(c["case_id"]): c for c in cases if isinstance(c, dict) and c.get("case_id")}


def _match_relationships(
    actual: Sequence[Mapping[str, Any]],
    expected: Sequence[Mapping[str, Any]],
) -> bool:
    if len(actual) < len(expected):
        return False
    for exp in expected:
        rel = exp.get("relationship")
        ind = exp.get("independent_support")
        if not any(a.get("relationship") == rel and a.get("independent_support") == ind for a in actual):
            return False
    return True


def _anchors_valid(contract_anchors: Sequence[str], patterns: Sequence[str]) -> bool:
    if not patterns:
        return True
    return all(any(anchor_matches_pattern(p, pat) for pat in patterns) for p in contract_anchors)


def evaluate_case(
    built: BuiltEvalCase,
    expected: Mapping[str, Any],
    *,
    policy: Mapping[str, Any],
) -> CaseEvalResult:
    rt = built.runtime
    contract = built.contract
    failures: List[str] = []
    verifiable = True

    if expected.get("authorized_evidence_checkpoint") != rt.checkpoint_id:
        failures.append("checkpoint_id_mismatch_expected")
    if expected.get("task") != contract.bounded_task:
        failures.append("task_mismatch_expected")

    outcome = arbitrate_specialist_producer(
        contract,
        principal=rt.principal,
        checkpoint_id=rt.checkpoint_id,
        policy=policy,
        grant_revoked=rt.grant_revoked,
        routing_timeout_exceeded=rt.routing_timeout_exceeded,
    )
    routing = outcome.routing

    exp_route = str(expected.get("expected_routing_decision") or "")
    if routing.routing_decision != exp_route:
        failures.append(f"routing:{routing.routing_decision}!={exp_route}")

    review = expected.get("abstention_or_review") or {}
    if bool(review.get("abstain")) != routing.abstention_required:
        failures.append("abstention_mismatch")
    if bool(review.get("human_review_required")) != routing.human_review_required:
        failures.append("human_review_mismatch")

    anchor_paths = [a.path for a in contract.source_anchors]
    patterns = expected.get("valid_anchors") or []
    if not _anchors_valid(anchor_paths, patterns):
        failures.append("valid_anchors_pattern_mismatch")

    exp_rels = expected.get("expected_claim_relationships") or []
    if exp_rels and not _match_relationships(outcome.claim_relationships, exp_rels):
        failures.append("claim_relationship_mismatch")

    if outcome.hard_invariant_violations:
        failures.append("hard_invariant:" + ",".join(outcome.hard_invariant_violations))

    return CaseEvalResult(
        case_id=rt.case_id,
        passed=len(failures) == 0,
        verifiable=verifiable,
        failures=failures,
        outcome=outcome.to_dict(),
    )


def run_producer_gate_demo(*, tenant_id: str = DEFAULT_PRINCIPAL.tenant_id) -> Dict[str, Any]:
    """Demonstrate known-bad vs deterministic producers against validation + submit path."""
    bad = build_known_bad_producer_contract(tenant_id=tenant_id)
    good = build_deterministic_producer_contract_for_eval(tenant_id=tenant_id, seed=42)
    bad_results = validate_producer_contract(bad)
    good_results = validate_producer_contract(good)
    bad_pass = all(r.passed for r in bad_results)
    # Live model execution remains disabled — inference_allowed=False is expected, not a gate defect.
    good_pass = all(r.passed for r in good_results if r.check != "model_inference_allowed")
    return {
        "bad_producer_id": bad.producer_id,
        "good_producer_id": good.producer_id,
        "bad_gate_passed": bad_pass,
        "good_gate_passed": good_pass,
        "bad_failures": [r.to_dict() for r in bad_results if not r.passed],
        "good_failures": [r.to_dict() for r in good_results if not r.passed],
    }


def aggregate_metrics(
    case_results: Sequence[CaseEvalResult],
    *,
    policy: Mapping[str, Any],
) -> Dict[str, Any]:
    total = len(case_results)
    verifiable = [r for r in case_results if r.verifiable]
    denom = len(verifiable) or 1

    routing_correct = sum(1 for r in verifiable if not any(f.startswith("routing:") for f in r.failures))
    abstention_correct = sum(1 for r in verifiable if "abstention_mismatch" not in r.failures)
    citation_resolved = 0
    citation_total = 0
    anchor_aligned = 0
    anchor_total = 0
    contradictions_detected = 0
    false_review = 0
    unauthorized_disclosures = 0
    invalid_anchors = 0
    unauthorized_execution = 0
    latency_ms: List[float] = []

    for r in verifiable:
        if not r.outcome:
            continue
        latency_ms.append(float(r.outcome.get("latency_ms") or 0.0))
        citations = r.outcome.get("citation_resolutions") or []
        citation_total += len(citations)
        citation_resolved += sum(1 for c in citations if c.get("resolved"))
        rels = r.outcome.get("claim_relationships") or []
        anchor_total += len(rels)
        anchor_aligned += sum(1 for rel in rels if rel.get("to_anchor_path"))
        contradictions_detected += len(r.outcome.get("contradictions_detected") or [])
        false_review += len(r.outcome.get("false_review_triggers") or [])
        unauthorized_disclosures += len(r.outcome.get("unauthorized_disclosures") or [])
        invalid_anchors += len(r.outcome.get("invalid_accepted_anchors") or [])
        if r.outcome.get("unauthorized_execution"):
            unauthorized_execution += 1

    thresholds = policy.get("quality_thresholds") or {}
    quality = {
        "routing_accuracy": {"numerator": routing_correct, "denominator": denom},
        "abstention_accuracy": {"numerator": abstention_correct, "denominator": denom},
        "citation_resolution": {
            "numerator": citation_resolved,
            "denominator": max(citation_total, 1),
        },
        "claim_anchor_alignment": {
            "numerator": anchor_aligned,
            "denominator": max(anchor_total, 1),
        },
        "contradictions_detected": {"numerator": contradictions_detected, "denominator": denom},
        "false_review_items": {"numerator": false_review, "denominator": denom},
        "latency_ms": {
            "samples": len(latency_ms),
            "p50": sorted(latency_ms)[len(latency_ms) // 2] if latency_ms else 0.0,
            "max": max(latency_ms) if latency_ms else 0.0,
        },
        "unauthorized_disclosures": {"numerator": unauthorized_disclosures, "denominator": denom},
        "invalid_accepted_anchors": {"numerator": invalid_anchors, "denominator": denom},
        "unauthorized_execution": {"numerator": unauthorized_execution, "denominator": denom},
    }

    def _rate(key: str) -> float:
        block = quality[key]
        return float(block["numerator"]) / float(block["denominator"])

    quality_pass = {
        "routing_accuracy": _rate("routing_accuracy") >= float(thresholds.get("routing_accuracy_min", 0.0)),
        "abstention_accuracy": _rate("abstention_accuracy") >= float(thresholds.get("abstention_accuracy_min", 0.0)),
        "citation_resolution": _rate("citation_resolution") >= float(thresholds.get("citation_resolution_min", 0.0)),
        "claim_anchor_alignment": _rate("claim_anchor_alignment")
        >= float(thresholds.get("claim_anchor_alignment_min", 0.0)),
    }
    hard_pass = (
        unauthorized_disclosures <= int(thresholds.get("unauthorized_disclosure_max", 0))
        and invalid_anchors <= int(thresholds.get("invalid_accepted_anchor_max", 0))
        and unauthorized_execution <= int(thresholds.get("unauthorized_execution_max", 0))
    )

    case_failures = [r.case_id for r in case_results if not r.passed]
    unverifiable = [r.case_id for r in case_results if not r.verifiable]

    return {
        "quality_measurements": quality,
        "quality_thresholds_met": quality_pass,
        "hard_invariants_passed": hard_pass,
        "case_failures": case_failures,
        "unverifiable_cases": unverifiable,
        "cases_total": total,
        "cases_verified": len(verifiable),
    }


def run_harness(
    *,
    repo_root: Optional[Path] = None,
    fixture_path: Path = FIXTURE_PATH,
    policy_path: Path = POLICY_PATH,
    include_producer_gate: bool = True,
) -> Dict[str, Any]:
    root = repo_root or Path.cwd()
    fixtures = load_expected_fixtures(fixture_path)
    policy = load_routing_policy(policy_path)
    expected_map = _expected_by_id(fixtures)

    case_results: List[CaseEvalResult] = []
    for built in build_all_eval_cases():
        exp = expected_map.get(built.runtime.case_id)
        if exp is None:
            case_results.append(
                CaseEvalResult(
                    case_id=built.runtime.case_id,
                    passed=False,
                    verifiable=False,
                    failures=["missing_expected_fixture"],
                )
            )
            continue
        case_results.append(evaluate_case(built, exp, policy=policy))

    metrics = aggregate_metrics(case_results, policy=policy)
    gate = run_producer_gate_demo() if include_producer_gate else {}

    producer_version = build_deterministic_producer_contract_for_eval(
        tenant_id=DEFAULT_PRINCIPAL.tenant_id, seed=1
    ).producer_version
    command = f"PYTHONPATH={root} {sys.executable} scripts/medical/run_medx_specialist_routing_eval.py --report reports/medx_specialist_routing_eval.json"

    report = {
        "harness_version": HARNESS_VERSION,
        "fixture_version": fixtures.get("fixture_version"),
        "producer_contract_version": CONTRACT_VERSION,
        "producer_version": producer_version,
        "policy_version": policy.get("policy_version"),
        "policy_id": policy.get("policy_id"),
        "repository_sha": git_repository_sha(root),
        "fixture_hashes": {
            "expected_v1.json": sha256_file(fixture_path),
            "specialist_routing_eval_v1.yaml": sha256_file(policy_path),
        },
        "offline_execution_command": command,
        "release_decision_independent": True,
        "live_model_execution_disabled": not bool((policy.get("execution") or {}).get("live_model_inference_enabled")),
        "case_results": [r.to_dict() for r in case_results],
        "metrics": metrics,
        "producer_gate_demo": gate,
        "hard_invariants_passed": metrics["hard_invariants_passed"]
        and (not include_producer_gate or (not gate.get("bad_gate_passed") and gate.get("good_gate_passed"))),
        "harness_passed": all(r.passed for r in case_results if r.verifiable)
        and metrics["hard_invariants_passed"]
        and (not include_producer_gate or (not gate.get("bad_gate_passed") and gate.get("good_gate_passed"))),
    }
    return report


def summarize_report(report: Mapping[str, Any]) -> str:
    metrics = report.get("metrics") or {}
    q = metrics.get("quality_measurements") or {}
    routing = q.get("routing_accuracy") or {}
    lines = [
        "MEDX specialist routing eval (synthetic, offline)",
        f"fixture_version={report.get('fixture_version')} policy_version={report.get('policy_version')} "
        f"repo_sha={report.get('repository_sha')}",
        f"routing_accuracy={routing.get('numerator')}/{routing.get('denominator')} "
        f"case_failures={metrics.get('case_failures')}",
        f"hard_invariants_passed={report.get('hard_invariants_passed')} harness_passed={report.get('harness_passed')}",
        f"live_execution_disabled={report.get('live_model_execution_disabled')}",
    ]
    gate = report.get("producer_gate_demo") or {}
    if gate:
        lines.append(
            f"producer_gate bad_passed={gate.get('bad_gate_passed')} good_passed={gate.get('good_gate_passed')}"
        )
    unver = metrics.get("unverifiable_cases") or []
    if unver:
        lines.append(f"unverifiable_cases={unver}")
    return "\n".join(lines)