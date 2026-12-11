"""Model gateway follow-up extraction — MG-01, metrics, and eval runner safety."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.medical.model_gateway.citation_mg01 import apply_mg01_citation_gate, finding_citation_valid
from src.medical.model_gateway.eval.dataset import (
    ADJUDICATION_PENDING,
    SYNTHETIC_DATA_TAG,
    FollowUpEvalDataset,
    FollowUpGoldLabel,
    FollowUpReportCase,
    load_followup_eval_dataset,
)
from src.medical.model_gateway.eval.metrics import ProviderEvalMetrics, accumulate_run
from src.medical.model_gateway.eval.runner import (
    ExternalProviderRefusedError,
    FollowUpEvalRunner,
    assert_provider_allowed,
)
from src.medical.model_gateway.followup_runner import FollowUpExtractionGateway
from src.medical.model_gateway.producers.deterministic_followup import PRODUCER_ID_DETERMINISTIC
from src.medical.model_gateway.producers.registry import (
    FollowUpProducerSpec,
    register_stub_model_producer,
)
from src.medical.model_gateway.tasks import FollowUpExtractionInput, FollowUpExtractionOutput, ImagingFinding


def test_dataset_fixture_loads_synthetic_pending_adjudication() -> None:
    ds = load_followup_eval_dataset()
    assert ds.is_synthetic
    assert ds.data_tag == SYNTHETIC_DATA_TAG
    assert ds.adjudication_status == ADJUDICATION_PENDING
    assert len(ds.reports) == 60


def test_mg01_abstains_on_hallucinated_sentence() -> None:
    report = "SYNTHETIC. 6 mm RUL nodule. Follow-up CT in 6 months."
    bad = FollowUpExtractionOutput(
        findings=[
            ImagingFinding(
                finding_text="fabricated",
                body_site="lung_rul",
                size_mm=6.0,
                recommended_action="ct_surveillance",
                recommended_interval="6_months",
                guideline_cited=None,
                source_sentence="This sentence is not in the report.",
                source_char_span=[0, 40],
            )
        ],
        abstain=False,
        producer_id=PRODUCER_ID_DETERMINISTIC,
    )
    gated = apply_mg01_citation_gate(report, bad)
    assert gated.abstain is True
    assert gated.abstain_reason == "MG-01_citation_invalid"


def test_deterministic_producer_cites_verbatim_sentence() -> None:
    report = (
        "SYNTHETIC CT — NOT FOR CLINICAL USE. Indeterminate 6 mm right upper lobe pulmonary nodule. "
        "Recommend follow-up CT in 6 months per Fleischner criteria."
    )
    gw = FollowUpExtractionGateway()
    out = gw.run_followup_extraction(FollowUpExtractionInput(report_text=report)).output
    assert out.abstain is False
    assert out.findings
    assert finding_citation_valid(report, out.findings[0])


def test_metrics_tiny_fixed_set() -> None:
    report_a = (
        "SYNTHETIC. Indeterminate 8 mm right upper lobe pulmonary nodule. "
        "Recommend follow-up CT in 12 months per Fleischner criteria."
    )
    report_b = "SYNTHETIC. No follow-up imaging is required."

    gw = FollowUpExtractionGateway()
    run_a = gw.run_followup_extraction(FollowUpExtractionInput(report_text=report_a))
    run_b = gw.run_followup_extraction(FollowUpExtractionInput(report_text=report_b))

    ds = FollowUpEvalDataset(
        dataset_id="tiny",
        data_tag=SYNTHETIC_DATA_TAG,
        adjudication_status=ADJUDICATION_PENDING,
        reports=[
            FollowUpReportCase("a", "pulmonary_nodule", report_a, "en"),
            FollowUpReportCase("b", "negative", report_b, "en"),
        ],
        gold_by_id={
            "a": FollowUpGoldLabel(
                "a",
                expect_abstain=False,
                actionable_findings=[
                    {
                        "body_site": "lung_rul",
                        "recommended_action": "ct_surveillance",
                        "recommended_interval": "12_months",
                    }
                ],
            ),
            "b": FollowUpGoldLabel("b", expect_abstain=False, actionable_findings=[]),
        },
    )

    metrics = ProviderEvalMetrics(provider_id=PRODUCER_ID_DETERMINISTIC)
    accumulate_run(metrics, report_text=report_a, gold=ds.gold_by_id["a"], run=run_a)
    accumulate_run(metrics, report_text=report_b, gold=ds.gold_by_id["b"], run=run_b)

    assert metrics.report_count == 2
    assert metrics.tp >= 1
    assert metrics.citation_validity_rate == 1.0
    assert metrics.hallucinated_finding_count == 0


def test_runner_refuses_external_provider_on_non_synthetic_dataset() -> None:
    ds = FollowUpEvalDataset(
        dataset_id="clinical_like",
        data_tag="DE_IDENTIFIED_CLINICAL",
        adjudication_status=ADJUDICATION_PENDING,
        reports=[FollowUpReportCase("x", "negative", "SYNTHETIC neg", "en")],
        gold_by_id={},
    )
    spec = FollowUpProducerSpec(
        producer_id="vendor.external",
        kind="external_model",
        version="1",
        requires_synthetic_dataset=True,
    )
    with pytest.raises(ExternalProviderRefusedError):
        assert_provider_allowed(ds, spec)


def test_runner_allows_external_provider_on_synthetic_dataset(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    root.mkdir()
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "dataset_id": "tmp",
                "data_tag": "SYNTHETIC",
                "adjudication_status": ADJUDICATION_PENDING,
                "reports_file": "reports.jsonl",
                "gold_file": "gold_labels.json",
            }
        ),
        encoding="utf-8",
    )
    report = "SYNTHETIC. 5 mm RUL nodule. Follow-up CT in 3 months."
    (root / "reports.jsonl").write_text(
        json.dumps({"report_id": "r1", "category": "pulmonary_nodule", "report_text": report}) + "\n",
        encoding="utf-8",
    )
    (root / "gold_labels.json").write_text(
        json.dumps({"adjudication_status": ADJUDICATION_PENDING, "labels": []}) + "\n",
        encoding="utf-8",
    )

    called: list[str] = []

    def stub(_inp: FollowUpExtractionInput) -> FollowUpExtractionOutput:
        called.append("ok")
        return FollowUpExtractionOutput(findings=[], abstain=True, abstain_reason="stub", producer_id="stub")

    register_stub_model_producer(stub)
    ds = load_followup_eval_dataset(root)
    runner = FollowUpEvalRunner()
    metrics = runner.run_providers(ds, ["s3m.stub.model.extract_imaging_followup"])
    assert called
    assert metrics[0].abstain_count == 1
