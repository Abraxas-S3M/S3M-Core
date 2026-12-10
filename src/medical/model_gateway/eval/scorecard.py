"""Markdown scorecard rendering for follow-up eval artifacts."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.model_gateway.eval.metrics import ProviderEvalMetrics


def render_scorecard_markdown(
    *,
    dataset_id: str,
    data_tag: str,
    adjudication_status: str,
    provider_metrics: List[ProviderEvalMetrics],
) -> str:
    lines = [
        "# Imaging follow-up extraction eval scorecard",
        "",
        f"- **Dataset**: `{dataset_id}`",
        f"- **Data tag**: `{data_tag}`",
        f"- **Gold adjudication**: {adjudication_status}",
        "",
        "| Provider | Precision | Recall | Interval acc. | Abstain rate | Citation valid | Hallucinations | p50 ms | p95 ms | $/report | $/1k |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for m in provider_metrics:
        d = m.to_dict()
        lines.append(
            f"| `{m.provider_id}` | {d['actionable_precision']:.3f} | {d['actionable_recall']:.3f} | "
            f"{d['interval_accuracy']:.3f} | {d['abstention_rate']:.3f} | {d['citation_validity_rate']:.3f} | "
            f"{d['hallucinated_finding_count']} | {d['latency_ms_p50']:.2f} | {d['latency_ms_p95']:.2f} | "
            f"{d['cost_per_report_usd']:.6f} | {d['cost_per_1000_reports_usd']:.4f} |"
        )
    lines.append("")
    lines.append("_Engineering eval only — gold labels pending radiologist adjudication._")
    lines.append("")
    return "\n".join(lines)


def build_artifact_payload(
    *,
    dataset_id: str,
    data_tag: str,
    adjudication_status: str,
    provider_metrics: List[ProviderEvalMetrics],
) -> Dict[str, Any]:
    return {
        "dataset_id": dataset_id,
        "data_tag": data_tag,
        "adjudication_status": adjudication_status,
        "providers": [m.to_dict() for m in provider_metrics],
    }