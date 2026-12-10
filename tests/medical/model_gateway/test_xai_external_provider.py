"""xAI / Grok external provider — recorded transport, egress policy, and gateway invoke."""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
import yaml

from src.medical.model_gateway.audit_store import MedxModelGatewayAuditStore, ensure_gateway_audit_schema
from src.medical.model_gateway.cost_ledger import MedxModelGatewayCostLedger
from src.medical.model_gateway.egress import EgressClient
from src.medical.model_gateway.gateway import MedxModelGateway
from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest
from src.medical.model_gateway.policy import ModelPricing, estimate_cost_usd, load_egress_policy
from src.medical.model_gateway.providers.xai import XaiProvider
from src.medical.task_router.execution import ModelExecutionGate


class _AllowGate(ModelExecutionGate):
    def try_execute(self, model_id: str) -> bool:
        return True


class RecordingTransport(httpx.BaseTransport):
    def __init__(self, handler) -> None:
        self.handler = handler
        self.call_count = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.call_count += 1
        return self.handler(request, self.call_count)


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


@pytest.fixture(autouse=True)
def _no_egress_backoff(monkeypatch) -> None:
    monkeypatch.setattr(
        "src.medical.model_gateway.egress.EgressClient._sleep_backoff",
        staticmethod(lambda attempt: None),
    )


@pytest.fixture
def gateway_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "medx_gateway.db"
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    from src.medical.workflow.db import reset_connection_cache

    reset_connection_cache()
    ensure_gateway_audit_schema(sqlite3.connect(str(db)))
    yield db
    reset_connection_cache()


def _xai_policy_file(tmp_path: Path) -> Path:
    doc = {
        "policy_version": "test.xai",
        "egress_allowed_hosts": ["api.x.ai"],
        "budgets": {"default": {"daily_usd_cap": "1000", "monthly_usd_cap": "5000"}},
        "tenants": {
            "tenant-synth-demo": {
                "data_residency": ["US"],
                "allowed_providers": ["external.xai.grok"],
            }
        },
        "providers": {
            "external.xai.grok": {
                "kind": "EXTERNAL_API",
                "vendor": "xai",
                "base_url": "https://api.x.ai/v1",
                "enabled": True,
                "baa_executed": False,
                "zero_data_retention": False,
                "api_key_env": "MEDX_XAI_API_KEY",
                "default_model": "grok-4.3",
                "data_residency": ["US"],
                "allowed_data_classes": ["SYNTHETIC", "PHI"],
                "models": {
                    "grok-4.3": {
                        "input_usd_per_mtok": "2",
                        "cached_input_usd_per_mtok": "0.5",
                        "output_usd_per_mtok": "10",
                        "context_window": 1048576,
                        "long_context_prompt_threshold": 200000,
                        "long_context_input_multiplier": "2",
                        "prices_verified_on": "2026-12-10",
                    }
                },
            },
        },
    }
    path = tmp_path / "medx_model_gateway.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return path


def _gateway(
    tmp_path: Path, transport: httpx.BaseTransport, monkeypatch: pytest.MonkeyPatch
) -> tuple[MedxModelGateway, httpx.BaseTransport]:
    cfg_path = _xai_policy_file(tmp_path)
    monkeypatch.setenv("S3M_MEDX_MODEL_GATEWAY_CONFIG", str(cfg_path))
    policy = load_egress_policy(cfg_path)
    egress = EgressClient(policy.egress_allowed_hosts, transport=transport)
    audit = MedxModelGatewayAuditStore()
    ledger = MedxModelGatewayCostLedger(audit.connection, policy)
    gw = MedxModelGateway(
        policy=policy,
        audit_store=audit,
        cost_ledger=ledger,
        execution_gate=_AllowGate(),
        inference_enabled=lambda: True,
    )
    xai_cfg = policy.providers["external.xai.grok"]
    gw.register_provider(XaiProvider(provider_cfg=xai_cfg, egress=egress))
    return gw, transport


def _req(**kwargs: object) -> GatewayRequest:
    defaults = {
        "request_id": "req-xai",
        "tenant_id": "tenant-synth-demo",
        "task_id": "summarize",
        "purpose": "synthetic_demo",
        "data_classification": DataClassification.SYNTHETIC,
        "messages": [GatewayMessage(role="user", content="SYNTHETIC demo prompt")],
        "evidence_refs": [],
    }
    defaults.update(kwargs)
    return GatewayRequest(**defaults)  # type: ignore[arg-type]


def test_recorded_response_success(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")
    statuses: List[int] = []

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        statuses.append(attempt)
        assert request.url.host == "api.x.ai"
        body = json.loads(request.content.decode("utf-8"))
        assert "tools" not in body
        assert body["model"] == "grok-4.3"
        return httpx.Response(200, json=_success_body('{"answer":"synthetic"}'))

    gw, transport = _gateway(tmp_path, RecordingTransport(handler), monkeypatch)
    resp = gw.invoke(_req())
    assert resp.status == "ok"
    assert resp.provider_id == "external.xai.grok"
    assert resp.usage.input_tokens == 100
    assert resp.usage.cached_input_tokens == 40
    assert transport.call_count == 1
    assert gw._audit.verify_chain()["valid"]  # noqa: SLF001


def test_retry_on_429(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        if attempt < 3:
            return httpx.Response(429, json={"error": "rate limit"})
        return httpx.Response(200, json=_success_body("ok"))

    gw, transport = _gateway(tmp_path, RecordingTransport(handler), monkeypatch)
    resp = gw.invoke(_req())
    assert resp.status == "ok"
    assert transport.call_count == 3


def test_timeout_error(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")

    class TimeoutTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out", request=request)

    gw, _ = _gateway(tmp_path, TimeoutTransport(), monkeypatch)
    resp = gw.invoke(_req())
    assert resp.status in {"error", "timeout"}


def test_schema_invalid_abstains(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        return httpx.Response(200, json=_success_body('{"unexpected": true}'))

    gw, _ = _gateway(tmp_path, RecordingTransport(handler), monkeypatch)
    resp = gw.invoke(
        _req(
            response_schema={
                "type": "object",
                "properties": {"answer": {"type": "string"}},
                "required": ["answer"],
            }
        )
    )
    assert resp.status == "abstained"
    assert resp.block_reason == "response_schema_validation_failed"


def test_phi_blocked_before_http(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDX_XAI_API_KEY", "test-key")

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        return httpx.Response(500)

    gw, transport = _gateway(tmp_path, RecordingTransport(handler), monkeypatch)
    resp = gw.invoke(_req(data_classification=DataClassification.PHI))
    assert resp.status == "blocked"
    assert "external_phi_requires_baa_and_zdr" in resp.block_reason
    assert transport.call_count == 0


def test_missing_key_blocks_without_crash(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MEDX_XAI_API_KEY", raising=False)

    def handler(request: httpx.Request, attempt: int) -> httpx.Response:
        return httpx.Response(500)

    gw, transport = _gateway(tmp_path, RecordingTransport(handler), monkeypatch)
    provider = gw._providers["external.xai.grok"]  # noqa: SLF001
    assert provider.health() is False
    resp = gw.invoke(_req())
    assert resp.status == "error"
    assert resp.block_reason == "api_key_missing"
    assert transport.call_count == 0


def test_long_context_doubles_input_cost() -> None:
    price = ModelPricing(
        model_id="grok-4.3",
        input_usd_per_mtok=Decimal("2"),
        cached_input_usd_per_mtok=Decimal("0.5"),
        output_usd_per_mtok=Decimal("10"),
        context_window=1_048_576,
        prices_verified_on="2026-12-10",
        long_context_prompt_threshold=200_000,
        long_context_input_multiplier=Decimal("2"),
    )
    from src.medical.model_gateway.models import TokenUsage

    short = estimate_cost_usd(price, TokenUsage(input_tokens=1000, output_tokens=100))
    long = estimate_cost_usd(price, TokenUsage(input_tokens=250_000, output_tokens=100))
    assert long > short


def test_shipped_yaml_lists_disabled_xai() -> None:
    policy = load_egress_policy(Path("configs/medical/medx_model_gateway.yaml"))
    xai = policy.providers.get("external.xai.grok")
    assert xai is not None
    assert xai.enabled is False
    assert DataClassification.SYNTHETIC in xai.allowed_data_classes
    assert xai.baa_executed is False
    assert "api.x.ai" in policy.egress_allowed_hosts