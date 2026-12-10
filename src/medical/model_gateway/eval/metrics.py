"""Aggregate metrics for follow-up extraction eval scorecards."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.medical.model_gateway.citation_mg01 import (
    citation_validity_rate,
    count_hallucinated_findings,
    finding_citation_valid,
)
from src.medical.model_gateway.eval.dataset import FollowUpEvalDataset, FollowUpGoldLabel
from src.medical.model_gateway.followup_runner import GatewayRunResult
from src.medical.model_gateway.tasks import FollowUpExtractionOutput, ImagingFinding


def _normalize_action(action: str) -> str:
    return action.strip().lower().replace("-", "_").replace(" ", "_")


def _finding_key(body_site: str, action: str) -> str:
    return f"{body_site.strip().lower()}|{_normalize_action(action)}"


def _predicted_actionable(output: FollowUpExtractionOutput) -> List[Tuple[str, Optional[str]]]:
    if output.abstain:
        return []
    rows: List[Tuple[str, Optional[str]]] = []
    for f in output.findings:
        if f.recommended_action:
            rows.append((_finding_key(f.body_site, f.recommended_action), f.recommended_interval))
    return rows


def _gold_actionable(gold: FollowUpGoldLabel) -> List[Tuple[str, Optional[str]]]:
    rows: List[Tuple[str, Optional[str]]] = []
    for raw in gold.actionable_findings:
        site = str(raw.get("body_site") or "unknown")
        action = str(raw.get("recommended_action") or "")
        interval = raw.get("recommended_interval")
        interval_s = str(interval) if interval is not None else None
        if action:
            rows.append((_finding_key(site, action), interval_s))
    return rows


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = int(round((pct / 100.0) * (len(ordered) - 1)))
    idx = max(0, min(idx, len(ordered) - 1))
    return ordered[idx]


@dataclass
class ProviderEvalMetrics:
    provider_id: str
    report_count: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    interval_matches: int = 0
    interval_total: int = 0
    abstain_count: int = 0
    citation_valid_sum: float = 0.0
    hallucinated_finding_count: int = 0
    latencies_ms: List[float] = field(default_factory=list)
    total_cost_usd: float = 0.0

    @property
    def precision_actionable(self) -> float:
        denom = self.tp + self.fp
        return self.tp / denom if denom else 1.0

    @property
    def recall_actionable(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else 1.0

    @property
    def interval_accuracy(self) -> float:
        return self.interval_matches / self.interval_total if self.interval_total else 1.0

    @property
    def abstention_rate(self) -> float:
        return self.abstain_count / self.report_count if self.report_count else 0.0

    @property
    def citation_validity_rate(self) -> float:
        return self.citation_valid_sum / self.report_count if self.report_count else 1.0

    @property
    def cost_per_report_usd(self) -> float:
        return self.total_cost_usd / self.report_count if self.report_count else 0.0

    @property
    def cost_per_1000_reports_usd(self) -> float:
        return self.cost_per_report_usd * 1000.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "report_count": self.report_count,
            "actionable_precision": round(self.precision_actionable, 6),
            "actionable_recall": round(self.recall_actionable, 6),
            "interval_accuracy": round(self.interval_accuracy, 6),
            "abstention_rate": round(self.abstention_rate, 6),
            "citation_validity_rate": round(self.citation_validity_rate, 6),
            "hallucinated_finding_count": self.hallucinated_finding_count,
            "latency_ms_p50": round(_percentile(self.latencies_ms, 50), 3),
            "latency_ms_p95": round(_percentile(self.latencies_ms, 95), 3),
            "cost_per_report_usd": round(self.cost_per_report_usd, 8),
            "cost_per_1000_reports_usd": round(self.cost_per_1000_reports_usd, 6),
            "confusion": {"tp": self.tp, "fp": self.fp, "fn": self.fn},
        }


def accumulate_run(
    metrics: ProviderEvalMetrics,
    *,
    report_text: str,
    gold: Optional[FollowUpGoldLabel],
    run: GatewayRunResult,
    pre_gate_output: Optional[FollowUpExtractionOutput] = None,
) -> None:
    metrics.report_count += 1
    out = run.output
    audit_out = pre_gate_output or out

    metrics.latencies_ms.append(run.latency_ms)
    metrics.total_cost_usd += run.estimated_cost_usd
    if out.abstain:
        metrics.abstain_count += 1

    metrics.citation_valid_sum += citation_validity_rate(report_text, audit_out)
    metrics.hallucinated_finding_count += count_hallucinated_findings(report_text, audit_out)

    if gold is None:
        return

    if gold.expect_abstain:
        if not out.abstain:
            metrics.fp += len(_predicted_actionable(out)) or 1
        return

    pred = {_finding_key_from_tuple(t): t[1] for t in _predicted_actionable(out)}
    truth = {_finding_key_from_tuple(t): t[1] for t in _gold_actionable(gold)}

    for key, interval in truth.items():
        if key in pred:
            metrics.tp += 1
            if interval is not None:
                metrics.interval_total += 1
                if pred[key] == interval:
                    metrics.interval_matches += 1
        else:
            metrics.fn += 1

    for key in pred:
        if key not in truth:
            metrics.fp += 1


def _finding_key_from_tuple(pair: Tuple[str, Optional[str]]) -> str:
    return pair[0]


def compute_provider_metrics(
    provider_id: str,
    dataset: FollowUpEvalDataset,
    runs: List[GatewayRunResult],
    *,
    report_texts: List[str],
    pre_gate_outputs: Optional[List[FollowUpExtractionOutput]] = None,
) -> ProviderEvalMetrics:
    if len(runs) != len(dataset.reports) or len(report_texts) != len(dataset.reports):
        raise ValueError("runs and report_texts must align with dataset.reports")

    metrics = ProviderEvalMetrics(provider_id=provider_id)
    pre_list = pre_gate_outputs or [None] * len(runs)
    for case, run, text, pre in zip(dataset.reports, runs, report_texts, pre_list):
        gold = dataset.gold_by_id.get(case.report_id)
        accumulate_run(metrics, report_text=text, gold=gold, run=run, pre_gate_output=pre)
    return metrics


def citation_validity_for_findings(report_text: str, findings: List[ImagingFinding]) -> float:
    if not findings:
        return 1.0
    ok = sum(1 for f in findings if finding_citation_valid(report_text, f))
    return ok / len(findings)