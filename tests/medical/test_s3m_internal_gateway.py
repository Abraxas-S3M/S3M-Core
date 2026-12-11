"""S3M-internal MEDX gateway — fake vLLM transport, no live network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from src.medical.admission import AdmissionVerdict
from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest
from src.medical.model_gateway.providers.s3m_internal import S3MInternalProvider
from src.medical.task_router.execution import get_model_execution_gate
from src.medical.task_router.models import MedxSpecialistTaskRequest, RouteOutcome, default_policy_version
from src.medical.task_router.registry import ProducerRegistration
from src.medical.task_router.router import MedxTaskRouter
from src.medical.task_router.service import register_trusted_snapshot
from src.llm_core.backends.vllm_attestation import AttestationVerifier, NullVerifier
from src.llm_core.backends.vllm_backend import VllmUrlPolicyError


class _FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self._body = body

    def read(self, n: int = -1) -> bytes:
        del n
        return self._body

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _StrictVerifier(AttestationVerifier):
    def verify(self, attestation_blob: bytes) -> bool:
        return bool(attestation_blob and attestation_blob != b"invalid")


def _allowed_admission(model_id: str) -> AdmissionVerdict:
    return AdmissionVerdict(model_id=model_id, admitted=True, inference_allowed=True, reasons=[])


def _transport_config(base_url: str, **extra: Any) -> dict[str, Any]:
    return {
        "transport": "vllm_private",
        "cost_per_1k_tokens_usd": 0.002,
        "vllm": {
            "base_url": base_url,
            "lab_mode": True,
            "attestation_verifier": NullVerifier(),
            "model_name": "medgemma-test",
            **extra,
        },
    }


def _gateway_request() -> GatewayRequest:
    return GatewayRequest(
        request_id="req-test-1",
        tenant_id="tenant-a",
        task_id="summarize_amended_report",
        purpose="clinician_review_queue",
        data_classification=DataClassification.SYNTHETIC,
        messages=[GatewayMessage(role="user", content="Summarize amended report")],
        preferred_engine_id="medgemma_2_e4b",
    )


def test_vllm_happy_path_fake_transport(tmp_path: Path) -> None:
    cortex = tmp_path / "cortex.yaml"
    cortex.write_text("engine_council:\n  context_budget_tokens:\n    default: 4096\n", encoding="utf-8")

    completion = {
        "choices": [{"message": {"content": "SYNTHETIC summary for clinician review."}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 8},
    }

    def urlopen(request, timeout=0, context=None):
        del timeout, context
        if request.full_url.endswith("/health"):
            return _FakeResponse(200, b'{"status":"ok"}')
        if request.full_url.endswith("/v1/chat/completions"):
            return _FakeResponse(200, json.dumps(completion).encode("utf-8"))
        return _FakeResponse(404, b"")

    cfg = _transport_config("http://127.0.0.1:8010", urlopen=urlopen, cortex_config_path=str(cortex))
    provider = S3MInternalProvider(
        provider_id="s3m.internal.medgemma",
        transport_overrides={"medgemma_2_e4b": cfg},
    )

    with patch("src.medical.model_gateway.providers.s3m_internal.evaluate_model_admission", _allowed_admission):
        result = provider.invoke(_gateway_request(), model_id="medgemma_2_e4b", deadline_ms=5000)

    assert not result.error
    assert "SYNTHETIC summary" in result.content
    assert result.usage.input_tokens == 12
    assert result.usage.output_tokens == 8


def test_attestation_failure_blocks_invoke() -> None:
    def urlopen(request, timeout=0, context=None):
        del timeout, context
        if request.full_url.endswith("/v1/attestation"):
            return _FakeResponse(200, b"invalid")
        if request.full_url.endswith("/health"):
            return _FakeResponse(200, b"ok")
        return _FakeResponse(200, b"{}")

    cfg = _transport_config(
        "http://127.0.0.1:8011",
        lab_mode=False,
        attestation_verifier=_StrictVerifier(),
        urlopen=urlopen,
    )
    provider = S3MInternalProvider(
        provider_id="s3m.internal.medgemma",
        transport_overrides={"medgemma_2_e4b": cfg},
    )
    with patch("src.medical.model_gateway.providers.s3m_internal.evaluate_model_admission", _allowed_admission):
        result = provider.invoke(_gateway_request(), model_id="medgemma_2_e4b", deadline_ms=5000)

    assert result.error
    assert "attestation" in result.error


def test_public_base_url_rejected() -> None:
    cfg = _transport_config("https://api.openai.com/v1")
    provider = S3MInternalProvider(
        provider_id="s3m.internal.medgemma",
        transport_overrides={"medgemma_2_e4b": cfg},
    )
    with pytest.raises(VllmUrlPolicyError):
        provider._get_vllm_backend("medgemma_2_e4b", cfg)


def test_router_gate_closed_falls_back_to_deterministic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "medx_gate_fallback.db"
    monkeypatch.setenv("MEDX_DB_PATH", str(db))
    from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton

    clear_medx_store_singleton()
    store = MedxPersistenceStore(db)

    register_trusted_snapshot(
        store,
        snapshot_id="snap-gw-fallback",
        tenant_id="tenant-a",
        patient_id="patient-demo-06",
        modalities=["fhir_diagnostic_report"],
        source_revision_keys=["tenant-a:medplum:rev-amended:abc123456789"],
        source_ids=["medplum"],
        payload={"amended_impression": "SYNTHETIC amended impression."},
    )

    model_producer = ProducerRegistration(
        producer_id="s3m.test.model_primary",
        producer_version="1.0.0",
        supported_tasks=frozenset({"summarize_amended_report"}),
        input_requirements={"modalities": ["fhir_diagnostic_report"], "min_source_revision_keys": 1},
        output_contract_version="s3m.medx.specialist_producer.v1",
        execution_mode="model",
        timeout_ms=5000,
        model_id="medgemma_2_e4b",
        registration_only=False,
    )

    router = MedxTaskRouter(store=store)
    monkeypatch.setattr(router._registry, "producers_for_task", lambda task_id: [model_producer])
    monkeypatch.setattr(
        router._registry,
        "get",
        lambda producer_id: model_producer if producer_id == model_producer.producer_id else None,
    )
    monkeypatch.setattr(
        router._registry,
        "evaluate_execution_eligibility",
        lambda producer, registry=None: type(
            "Elig",
            (),
            {
                "producer_id": producer.producer_id,
                "registered": True,
                "execution_eligible": True,
                "exclusion_reasons": [],
                "to_dict": lambda self: {"producer_id": producer.producer_id, "execution_eligible": True},
            },
        )(),
    )

    gate = get_model_execution_gate()
    gate.reset()
    req = MedxSpecialistTaskRequest(
        task_id="summarize_amended_report",
        purpose="clinician_review_queue",
        authorized_snapshot_id="snap-gw-fallback",
        available_modalities=frozenset({"fhir_diagnostic_report"}),
        policy_version=default_policy_version(),
        tenant_id="tenant-a",
        patient_id="patient-demo-06",
    )
    result = router.route(req)
    assert result["outcome"] == RouteOutcome.COMPLETED
    assert result["decision"].get("model_execution_fallback")
    assert result["decision"]["model_execution_fallback"]["reason"] == "model_execution_gate_closed"
    assert gate.call_count == 0

    clear_medx_store_singleton()
