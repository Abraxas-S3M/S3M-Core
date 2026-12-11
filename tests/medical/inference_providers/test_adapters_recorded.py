"""Adapter tests against recorded HTTP transports (no live network)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.medical.inference_providers.base import ChatCompletionRequest
from src.medical.inference_providers.catalog import validate_catalog_document, MedxProviderCatalog
from src.medical.inference_providers.registry import MedxInferenceProviderRegistry
from src.medical.inference_providers.transport import HttpRequest, HttpResponse, RecordedExchange, RecordedTransport

_REPO = Path(__file__).resolve().parents[3]
_CATALOG = _REPO / "configs" / "medical" / "medx_model_gateway.yaml"


def _catalog_with_enabled(*provider_ids: str) -> MedxProviderCatalog:
    from src.medical.model_gateway.catalog import legacy_catalog_document

    legacy = legacy_catalog_document().model_dump(mode="python")
    for pid in provider_ids:
        legacy["providers"][pid]["enabled"] = True
    doc = validate_catalog_document(
        {
            "version": 1,
            "domain": "medx",
            "providers": {pid: legacy["providers"][pid] for pid in provider_ids},
        }
    )
    return MedxProviderCatalog(document=doc, source_path=_CATALOG)


def test_openai_compatible_adapter_recorded() -> None:
    transport = RecordedTransport(
        [
            RecordedExchange(
                method="POST",
                url_suffix="/chat/completions",
                status=200,
                response={
                    "model": "gpt-4o-mini",
                    "choices": [{"message": {"content": "synthetic impression"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                },
            )
        ]
    )
    registry = MedxInferenceProviderRegistry(
        _catalog_with_enabled("openai"),
        transport=transport,
        environ={"OPENAI_API_KEY": "test-key"},
    )
    adapter = registry.build_adapter("openai")
    result = adapter.complete(ChatCompletionRequest(prompt="Hello", max_tokens=32))
    assert result.text == "synthetic impression"
    assert result.provider_id == "openai"
    req = transport.seen_requests[0]
    assert req.headers.get("Authorization") == "Bearer test-key"


def test_mistral_openai_compatible_recorded() -> None:
    transport = RecordedTransport(
        [
            RecordedExchange(
                method="POST",
                url_suffix="/chat/completions",
                status=200,
                response={
                    "model": "mistral-small-latest",
                    "choices": [{"message": {"content": "EU-hosted reply"}}],
                    "usage": {},
                },
            )
        ]
    )
    registry = MedxInferenceProviderRegistry(
        _catalog_with_enabled("mistral"),
        transport=transport,
        environ={"MISTRAL_API_KEY": "mistral-test"},
    )
    result = registry.build_adapter("mistral").complete(ChatCompletionRequest(prompt="Hi"))
    assert "EU-hosted" in result.text


def test_azure_foundry_api_version_on_url() -> None:
    transport = RecordedTransport(
        [
            RecordedExchange(
                method="POST",
                url_suffix="/chat/completions",
                status=200,
                response={
                    "model": "gpt-4o",
                    "choices": [{"message": {"content": "azure"}}],
                    "usage": {},
                },
            )
        ]
    )
    catalog = _catalog_with_enabled("azure_foundry")
    raw = catalog.document.model_dump(mode="python")
    raw["providers"]["azure_foundry"]["connection"]["base_url"] = "https://example.openai.azure.com"
    raw["providers"]["azure_foundry"]["connection"]["deployment_name"] = "medx-bench"
    doc = validate_catalog_document(
        {"version": catalog.document.version, "domain": "medx", "providers": raw["providers"]}
    )
    catalog = MedxProviderCatalog(document=doc, source_path=_CATALOG)
    registry = MedxInferenceProviderRegistry(
        catalog,
        transport=transport,
        environ={"AZURE_OPENAI_API_KEY": "az"},
    )
    registry.build_adapter("azure_foundry").complete(ChatCompletionRequest(prompt="x"))
    assert "api-version=2024-10-21" in transport.seen_requests[0].url


def test_vertex_adapter_recorded() -> None:
    transport = RecordedTransport(
        [
            RecordedExchange(
                method="POST",
                url_suffix=":generateContent",
                status=200,
                response={
                    "candidates": [{"content": {"parts": [{"text": "gemini flash output"}]}}],
                    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 5},
                },
            )
        ]
    )
    catalog = _catalog_with_enabled("google_vertex_gemini")
    raw = catalog.document.model_dump(mode="python")
    raw["providers"]["google_vertex_gemini"]["connection"]["project_id"] = "bench-project"
    doc = validate_catalog_document(
        {"version": 1, "domain": "medx", "providers": raw["providers"]}
    )
    catalog = MedxProviderCatalog(document=doc, source_path=_CATALOG)
    registry = MedxInferenceProviderRegistry(
        catalog,
        transport=transport,
        environ={"GOOGLE_APPLICATION_CREDENTIALS": "token"},
    )
    result = registry.build_adapter("google_vertex_gemini").complete(ChatCompletionRequest(prompt="dx?"))
    assert result.text == "gemini flash output"


def test_anthropic_adapter_recorded() -> None:
    transport = RecordedTransport(
        [
            RecordedExchange(
                method="POST",
                url_suffix="/v1/messages",
                status=200,
                response={
                    "model": "claude-3-5-haiku-20241022",
                    "content": [{"type": "text", "text": "haiku tier"}],
                    "usage": {"input_tokens": 8, "output_tokens": 3},
                },
            )
        ]
    )
    req_headers = None

    class _CaptureTransport(RecordedTransport):
        def __call__(self, request: HttpRequest) -> HttpResponse:
            nonlocal req_headers
            req_headers = dict(request.headers)
            return super().__call__(request)

    capture = _CaptureTransport(transport._exchanges)
    registry = MedxInferenceProviderRegistry(
        _catalog_with_enabled("anthropic"),
        transport=capture,
        environ={"ANTHROPIC_API_KEY": "ant"},
    )
    text = registry.build_adapter("anthropic").complete(ChatCompletionRequest(prompt="chart")).text
    assert text == "haiku tier"
    assert req_headers is not None
    assert req_headers.get("anthropic-version") == "2023-06-01"
    assert req_headers.get("x-api-key") == "ant"


def test_mg02_s3m_internal_lab_mode_recorded() -> None:
    transport = RecordedTransport(
        [
            RecordedExchange(
                method="POST",
                url_suffix="/chat/completions",
                status=200,
                response={
                    "model": "mistral-small",
                    "choices": [{"message": {"content": "sovereign vllm"}}],
                    "usage": {},
                },
            )
        ]
    )
    catalog = _catalog_with_enabled("s3m_internal")
    raw = catalog.document.model_dump(mode="python")
    raw["providers"]["s3m_internal"]["connection"]["lab_mode"] = True
    doc = validate_catalog_document({"version": 1, "domain": "medx", "providers": raw["providers"]})
    catalog = MedxProviderCatalog(document=doc, source_path=_CATALOG)
    registry = MedxInferenceProviderRegistry(catalog, transport=transport)
    result = registry.build_adapter("s3m_internal").complete(ChatCompletionRequest(prompt="local"))
    assert result.text == "sovereign vllm"


def test_mg02_url_policy_without_lab_mode_raises() -> None:
    transport = RecordedTransport([])
    catalog = _catalog_with_enabled("s3m_internal")
    raw = catalog.document.model_dump(mode="python")
    raw["providers"]["s3m_internal"]["connection"]["base_url"] = "https://api.openai.com/v1"
    raw["providers"]["s3m_internal"]["connection"]["lab_mode"] = False
    doc = validate_catalog_document({"version": 1, "domain": "medx", "providers": raw["providers"]})
    catalog = MedxProviderCatalog(document=doc, source_path=_CATALOG)
    registry = MedxInferenceProviderRegistry(catalog, transport=transport)
    with pytest.raises(RuntimeError, match="mg02_url_policy_denied"):
        registry.build_adapter("s3m_internal").complete(ChatCompletionRequest(prompt="x"))
