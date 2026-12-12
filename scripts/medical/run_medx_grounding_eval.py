#!/usr/bin/env python3
"""Run offline MEDX grounding eval — fake knowledge provider, synthetic questions only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.grounding.eval_harness import (  # noqa: E402
    FakeKnowledgeSearch,
    load_cases,
    load_thresholds,
    run_eval,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX grounding offline eval (synthetic).")
    parser.add_argument(
        "--report",
        default="reports/medx_grounding_eval.json",
        help="Machine-readable JSON report path",
    )
    parser.add_argument(
        "--questions",
        default="evals/medx_grounding/questions.json",
        help="Eval question fixtures",
    )
    parser.add_argument(
        "--knowledge-hits",
        default="evals/medx_grounding/knowledge_hits.json",
        help="Fake provider knowledge hits keyed by source id",
    )
    parser.add_argument(
        "--policy",
        default="configs/medical/medx_grounding_eval.yaml",
        help="Threshold policy",
    )
    args = parser.parse_args()

    hits_path = (REPO_ROOT / args.knowledge_hits).resolve()
    hits = json.loads(hits_path.read_text(encoding="utf-8"))
    knowledge = FakeKnowledgeSearch(hits)

    report = run_eval(
        cases=load_cases((REPO_ROOT / args.questions).resolve()),
        knowledge=knowledge,
        thresholds=load_thresholds((REPO_ROOT / args.policy).resolve()),
    )
    report_path = (REPO_ROOT / args.report).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    metrics = report["metrics"]
    print(
        "citation_precision={citation_precision:.3f} "
        "unsupported_claim_rate={unsupported_claim_rate:.3f} "
        "abstention_correctness={abstention_correctness:.3f} "
        "passed={passed}".format(
            passed=report["harness_passed"],
            **metrics,
        )
    )
    print(f"report_written={report_path}")
    return 0 if report.get("harness_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())