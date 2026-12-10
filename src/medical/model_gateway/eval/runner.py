"""Eval runner — refuses external providers unless dataset is tagged SYNTHETIC."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

from src.medical.model_gateway.eval.dataset import (
    SYNTHETIC_DATA_TAG,
    FollowUpEvalDataset,
    load_followup_eval_dataset,
)
from src.medical.model_gateway.eval.metrics import ProviderEvalMetrics, compute_provider_metrics
from src.medical.model_gateway.eval.scorecard import build_artifact_payload, render_scorecard_markdown
from src.medical.model_gateway.followup_runner import FollowUpExtractionGateway, GatewayRunResult
from src.medical.model_gateway.producers.registry import (
    FollowUpProducerSpec,
    list_followup_producers,
    resolve_producer,
)
from src.medical.model_gateway.tasks import FollowUpExtractionInput


class ExternalProviderRefusedError(RuntimeError):
    """External model provider blocked because dataset is not synthetic."""


@dataclass(frozen=True)
class FollowUpEvalConfig:
    output_dir: Path
    cost_per_call_by_provider: dict[str, float]

    @staticmethod
    def default(repo_root: Path) -> FollowUpEvalConfig:
        return FollowUpEvalConfig(
            output_dir=repo_root / "artifacts" / "medical" / "eval",
            cost_per_call_by_provider={},
        )


def assert_provider_allowed(dataset: FollowUpEvalDataset, spec: FollowUpProducerSpec) -> None:
    if spec.requires_synthetic_dataset and dataset.data_tag.upper() != SYNTHETIC_DATA_TAG:
        raise ExternalProviderRefusedError(
            f"refusing external provider {spec.producer_id}: dataset data_tag={dataset.data_tag!r} "
            f"(required {SYNTHETIC_DATA_TAG})"
        )


class FollowUpEvalRunner:
    def __init__(self, *, gateway: Optional[FollowUpExtractionGateway] = None) -> None:
        self._gateway = gateway or FollowUpExtractionGateway()

    def run_providers(
        self,
        dataset: FollowUpEvalDataset,
        provider_ids: Sequence[str],
        *,
        cost_per_call_by_provider: Optional[dict[str, float]] = None,
    ) -> List[ProviderEvalMetrics]:
        costs = cost_per_call_by_provider or {}
        all_metrics: List[ProviderEvalMetrics] = []
        for pid in provider_ids:
            resolved = resolve_producer(pid)
            if resolved is None:
                raise ValueError(f"unknown provider: {pid}")
            spec, _fn = resolved
            assert_provider_allowed(dataset, spec)

            runs: List[GatewayRunResult] = []
            texts: List[str] = []
            for case in dataset.reports:
                texts.append(case.report_text)
                cost = float(costs.get(pid, 0.0))
                runs.append(
                    self._gateway.run_followup_extraction(
                        FollowUpExtractionInput(
                            report_text=case.report_text,
                            report_id=case.report_id,
                            locale_hint=case.locale,
                        ),
                        producer_id=pid,
                        cost_per_call_usd=cost,
                    )
                )
            all_metrics.append(compute_provider_metrics(pid, dataset, runs, report_texts=texts))
        return all_metrics

    def write_artifacts(
        self,
        *,
        dataset: FollowUpEvalDataset,
        provider_metrics: List[ProviderEvalMetrics],
        output_dir: Path,
        run_id: str = "followup_eval_latest",
    ) -> tuple[Path, Path]:
        output_dir.mkdir(parents=True, exist_ok=True)
        json_path = output_dir / f"{run_id}.json"
        md_path = output_dir / f"{run_id}.md"
        payload = build_artifact_payload(
            dataset_id=dataset.dataset_id,
            data_tag=dataset.data_tag,
            adjudication_status=dataset.adjudication_status,
            provider_metrics=provider_metrics,
        )
        json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        md_path.write_text(
            render_scorecard_markdown(
                dataset_id=dataset.dataset_id,
                data_tag=dataset.data_tag,
                adjudication_status=dataset.adjudication_status,
                provider_metrics=provider_metrics,
            ),
            encoding="utf-8",
        )
        return json_path, md_path


def default_provider_ids() -> List[str]:
    return [spec.producer_id for spec in list_followup_producers()]


def run_followup_eval(
    *,
    dataset_root: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    provider_ids: Optional[Sequence[str]] = None,
) -> dict:
    repo_root = Path(__file__).resolve().parents[4]
    dataset = load_followup_eval_dataset(dataset_root)
    runner = FollowUpEvalRunner()
    pids = list(provider_ids) if provider_ids else default_provider_ids()
    metrics = runner.run_providers(dataset, pids)
    out_dir = output_dir or (repo_root / "artifacts" / "medical" / "eval")
    json_path, md_path = runner.write_artifacts(dataset=dataset, provider_metrics=metrics, output_dir=out_dir)
    return {
        "dataset_id": dataset.dataset_id,
        "providers": [m.to_dict() for m in metrics],
        "json_artifact": str(json_path),
        "markdown_artifact": str(md_path),
    }