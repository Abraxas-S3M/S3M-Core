"""MEDX external model gateway — recorded transport, policy, retries, and egress."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import pytest
import yaml

from src.medical.model_gateway.config import ModelGatewayConfig, ModelPriceConfig, load_model_gateway_config
from src.medical.model_gateway.gateway import ModelGateway
from src.medical.model_gateway.types import ChatMessage, MedxDataClass, ProviderCompletionRequest


@pytest.fixture(autouse=True)
def _no_egress_backoff(monkeypatch) -> None:
    monkeypatch.setattr(
        "src.medical.model_gateway.egress.EgressClient._sleep_backoff",
        staticmethod(lambda attempt: None),
    )


def _success_body(content: str) -> Dict[str, Any]:
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": 40},
        },
    }


class RecordingTransport(httpx.BaseTransport):
    """Captures outbound HTTP for tests without live network calls."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.call_count = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.call_count += 1
        return self.handler(request, self.call_count)


@pytest.fixture
def gateway_config(tmp_path: Path) -> ModelGatewayConfig:
    cfg = {
        "egress_allowed_hosts": ["api.x.ai"],
        "providers": [
            {
                "id": "xai",
                "type": "xai",
                "enabled": True,
                "base_url": "https://api.x.ai/v1",
                "api_key_env": "MEDX_XAI_API_KEY",
                "policy": {
                    "allowed_data_classes": ["SYNTHETIC"],
                    "baa_executed": False,
                    "zero_data_retention": False,
                },
                "models": [
                    {
                        "id": "grok-4.3",
                        "enabled": True,
                        "default": True,
                        "input_per_million_usd": 2.0,
                        "output_per_million_usd": 10.0,
                        "long_context_prompt_threshold": 200000,
                        "long_context_input_multiplier": 2.0,
                        "prices_verified_on": "2026-12-10",
                    }
                ],
            }
        ],
    }
    path = tmp_path / "medx_model_gateway.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return load_model_gateway_config(path)


def test_recorded_response_success(monkeypatch, gateway_config: ModelGatewayConfig) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        assert request.url.host == "api.x.ai"
        body = json.loads(request.content.decode("utf-8"))
        assert "tools" not in body
        assert body["model"] == "grok-4.3"
        return httpx.Response(200, json=_success_body('{"answer":"synthetic"}'))

    transport = RecordingTransport(handler)
    gw = ModelGateway(gateway_config, transport=transport)
    result = gw.complete(
        ProviderCompletionRequest(
            provider_id="xai",
            model="grok-4.3",
            messages=[ChatMessage("user", "SYNTHETIC demo prompt")],
            data_class=MedxDataClass.SYNTHETIC,
        )
    )

    assert result.abstained is False
    assert result.content == '{"answer":"synthetic"}'
    assert result.usage.prompt_tokens == 100
    assert result.usage.cached_prompt_tokens == 40
    assert transport.call_count == 1
    assert gw.egress_audit.memory_events[-1]["destination_host"] == "api.x.ai"


def test_retry_on_429(monkeypatch, gateway_config: ModelGatewayConfig) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")
    statuses: List[int] = []

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        statuses.append(attempt)
        if attempt < 3:
            return httpx.Response(429, json={"error": "rate limit"})
        return httpx.Response(200, json=_success_body("ok"))

    transport = RecordingTransport(handler)
    gw = ModelGateway(gateway_config, transport=transport)
    result = gw.complete(
        ProviderCompletionRequest(
            provider_id="xai",
            model="grok-4.3",
            messages=[ChatMessage("user", "SYNTHETIC")],
            data_class=MedxDataClass.SYNTHETIC,
        )
    )

    assert result.abstained is False
    assert transport.call_count == 3
    assert statuses == [1, 2, 3]


def test_timeout_abstains(monkeypatch, gateway_config: ModelGatewayConfig) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")

    class TimeoutTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out", request=request)

    gw = ModelGateway(gateway_config, transport=TimeoutTransport())
    with pytest.raises(httpx.ReadTimeout):
        gw.complete(
            ProviderCompletionRequest(
                provider_id="xai",
                model="grok-4.3",
                messages=[ChatMessage("user", "SYNTHETIC")],
                data_class=MedxDataClass.SYNTHETIC,
            )
        )


def test_schema_invalid_abstains(monkeypatch, gateway_config: ModelGatewayConfig) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        return httpx.Response(200, json=_success_body('{"unexpected": true}'))

    gw = ModelGateway(gateway_config, transport=RecordingTransport(handler))
    result = gw.complete(
        ProviderCompletionRequest(
            provider_id="xai",
            model="grok-4.3",
            messages=[ChatMessage("user", "SYNTHETIC")],
            data_class=MedxDataClass.SYNTHETIC,
            json_schema={
                "name": "demo",
                "schema": {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "string"}}},
            },
        )
    )

    assert result.abstained is True
    assert result.abstain_reason and "missing_fields" in result.abstain_reason


def test_phi_blocked_before_http(monkeypatch, gateway_config: ModelGatewayConfig) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")
    transport = RecordingTransport(lambda *a: httpx.Response(500))

    gw = ModelGateway(gateway_config, transport=transport)
    result = gw.complete(
        ProviderCompletionRequest(
            provider_id="xai",
            model="grok-4.3",
            messages=[ChatMessage("user", "real patient name")],
            data_class=MedxDataClass.PHI,
        )
    )

    assert result.blocked_before_http is True
    assert result.abstained is True
    assert "PHI" in (result.abstain_reason or "")
    assert transport.call_count == 0


def test_phi_requires_baa_and_zdr_when_allowed(monkeypatch, tmp_path: Path) -> None:
    cfg = {
        "egress_allowed_hosts": ["api.x.ai"],
        "providers": [
            {
                "id": "xai",
                "type": "xai",
                "enabled": True,
                "base_url": "https://api.x.ai/v1",
                "policy": {
                    "allowed_data_classes": ["SYNTHETIC", "PHI"],
                    "baa_executed": False,
                    "zero_data_retention": False,
                },
                "models": [{"id": "grok-4.3", "enabled": True, "input_per_million_usd": 1, "output_per_million_usd": 1}],
            }
        ],
    }
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")
    transport = RecordingTransport(lambda *a: httpx.Response(500))
    gw = ModelGateway(load_model_gateway_config(path), transport=transport)
    result = gw.complete(
        ProviderCompletionRequest(
            provider_id="xai",
            model="grok-4.3",
            messages=[ChatMessage("user", "patient-identifying")],
            data_class=MedxDataClass.PHI,
        )
    )
    assert result.blocked_before_http is True
    assert "baa_executed" in (result.abstain_reason or "")
    assert transport.call_count == 0


def test_missing_key_unhealthy_not_crash(gateway_config: ModelGatewayConfig) -> None:
    gw = ModelGateway(gateway_config, transport=RecordingTransport(lambda *a: httpx.Response(500)))
    health = gw.provider_health("xai")
    assert health.healthy is False
    assert health.detail == "api_key_missing"
    result = gw.complete(
        ProviderCompletionRequest(
            provider_id="xai",
            model="grok-4.3",
            messages=[ChatMessage("user", "SYNTHETIC")],
            data_class=MedxDataClass.SYNTHETIC,
        )
    )
    assert result.abstained is True
    assert result.abstain_reason == "api_key_missing"


def test_long_context_doubles_input_cost() -> None:
    price = ModelPriceConfig(
        model_id="grok-4.3",
        input_per_million_usd=2.0,
        output_per_million_usd=10.0,
        long_context_prompt_threshold=200_000,
        long_context_input_multiplier=2.0,
    )
    short = price.estimate_cost_usd(prompt_tokens=1000, completion_tokens=100)
    long = price.estimate_cost_usd(prompt_tokens=250_000, completion_tokens=100)
    assert long > short
    assert pytest.approx(short, rel=1e-6) == (1000 / 1e6) * 2.0 + (100 / 1e6) * 10.0
    assert pytest.approx(long, rel=1e-6) == (250_000 / 1e6) * 2.0 * 2.0 + (100 / 1e6) * 10.0


def test_shipped_yaml_has_disabled_grok_models() -> None:
    cfg = load_model_gateway_config(Path("configs/medical/medx_model_gateway.yaml"))
    xai = cfg.provider("xai")
    assert xai is not None
    assert xai.enabled is False
    assert xai.policy.baa_executed is False
    for model in xai.models:
        assert model.enabled is False