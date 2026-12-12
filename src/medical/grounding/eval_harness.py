"""Offline grounding eval — synthetic questions, fake knowledge, threshold checks."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

import yaml

from src.medical.grounding.answer import GroundedAnswerService
from src.medical.grounding.models import EvalQuestionCase
from src.medical.grounding.retriever import EvidenceRetriever


@dataclass(frozen=True)
class EvalThresholds:
    min_citation_precision: float
    max_unsupported_claim_rate: float
    min_abstention_correctness: float


def load_thresholds(path: Path) -> EvalThresholds:
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(doc, dict):
        doc = {}
    return EvalThresholds(
        min_citation_precision=float(doc.get("min_citation_precision", 0.85)),
        max_unsupported_claim_rate=float(doc.get("max_unsupported_claim_rate", 0.05)),
        min_abstention_correctness=float(doc.get("min_abstention_correctness", 1.0)),
    )


def load_cases(path: Path) -> List[EvalQuestionCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("eval cases must be a JSON array")
    return [EvalQuestionCase.model_validate(row) for row in raw]


class FakeKnowledgeSearch:
    """Deterministic knowledge hits for eval — no HTTP."""

    def __init__(self, hits: Dict[str, List[Dict[str, Any]]]) -> None:
        self._hits = hits

    def search(self, source: str, query: str) -> Dict[str, Any]:
        records = self._hits.get(source, [])
        return {
            "source": source,
            "query": query,
            "licence": "synthetic-eval",
            "results": records,
        }


def run_eval(
    *,
    cases: List[EvalQuestionCase],
    knowledge: FakeKnowledgeSearch,
    thresholds: EvalThresholds,
) -> Dict[str, Any]:
    retriever = EvidenceRetriever(knowledge=knowledge)
    answerer = GroundedAnswerService()

    cite_num = 0
    cite_den = 0
    unsupported = 0
    abstain_correct = 0
    abstain_total = 0
    allowed_pack_cites: set[str] = set()

    case_rows: List[Dict[str, Any]] = []
    for case in cases:
        case_retriever = (
            EvidenceRetriever(knowledge=FakeKnowledgeSearch({}))
            if case.should_abstain
            else retriever
        )
        pack = case_retriever.retrieve(case.question, case.context, case.domains)
        answer = answerer.answer(case.question, pack)
        expected = set(case.expected_refs)
        retrieved = set(pack.refs)
        allowed_pack_cites = set(pack.citation_refs)
        if case.should_abstain:
            abstain_total += 1
            if answer.abstained:
                abstain_correct += 1
        for claim in answer.claims:
            for cite in claim.citations:
                cite_den += 1
                if cite in allowed_pack_cites:
                    cite_num += 1
                else:
                    unsupported += 1
        if expected and not case.should_abstain:
            overlap = len(retrieved & expected) / max(len(expected), 1)
        else:
            overlap = 1.0 if case.should_abstain and answer.abstained else 0.0
        case_rows.append(
            {
                "case_id": case.case_id,
                "abstained": answer.abstained,
                "retrieved_refs": sorted(retrieved),
                "expected_overlap": overlap,
            }
        )

    citation_precision = (cite_num / cite_den) if cite_den else 1.0
    unsupported_rate = (unsupported / cite_den) if cite_den else 0.0
    abstention_correctness = (abstain_correct / abstain_total) if abstain_total else 1.0

    passed = (
        citation_precision >= thresholds.min_citation_precision
        and unsupported_rate <= thresholds.max_unsupported_claim_rate
        and abstention_correctness >= thresholds.min_abstention_correctness
    )
    return {
        "harness_passed": passed,
        "metrics": {
            "citation_precision": citation_precision,
            "unsupported_claim_rate": unsupported_rate,
            "abstention_correctness": abstention_correctness,
        },
        "thresholds": {
            "min_citation_precision": thresholds.min_citation_precision,
            "max_unsupported_claim_rate": thresholds.max_unsupported_claim_rate,
            "min_abstention_correctness": thresholds.min_abstention_correctness,
        },
        "cases": case_rows,
    }
