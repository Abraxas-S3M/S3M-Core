"""MX-02 — single gateway provider catalog and denylist enforcement on invoke."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from src.medical.model_gateway.catalog import (
    assert_no_duplicate_provider_ids_across_files,
    gateway_catalog_path,
    legacy_catalog_document,
    load_gateway_provider_catalog,
)
from src.medical.model_gateway.gateway import MedxModelGateway
from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest, ProviderKind
from src.medical.model_gateway.policy import EgressPolicy, TenantBudgetCaps, TenantConfig, load_egress_policy
from src.medical.model_gateway.providers.mock import MockProvider
from src.medical.task_router.execution import ModelExecutionGate


class _AllowGate(ModelExecutionGate):
    def try_execute(self, model_id: str) -> bool:
        return True


def test_shipped_catalog_single_loader() -> None:
    catalog = load_gateway_provider_catalog()
    assert catalog.source_path == gateway_catalog_path()
    assert "deepseek" in catalog.providers
    assert catalog.providers["deepseek"].denylisted is True


def test_legacy_inference_projection_includes_expected_ids() -> None:
    doc = legacy_catalog_document()
    expected = {
        "openai",
        "google_vertex_gemini",
        "anthropic",
        "mistral",
        "azure_foundry",
        "s3m_internal",
        "deepseek",
        "deepseek_self_hosted",
    }
    assert set(doc.providers.keys()) == expected


def test_duplicate_provider_ids_in_legacy_inference_file_rejected(tmp_path: Path) -> None:
    gateway = yaml.safe_load(gateway_catalog_path().read_text(encoding="utf-8"))
    legacy_path = tmp_path / "medx_inference_providers.yaml"
    legacy_path.write_text(
        yaml.safe_dump({"version": 1, "domain": "medx", "providers": {"deepseek": {"adapter": "openai_compatible"}}}),
        encoding="utf-8",
    )
    import src.medical.model_gateway.catalog as catalog_mod

    original = catalog_mod._LEGACY_INFERENCE_PATH
    try:
        catalog_mod._LEGACY_INFERENCE_PATH = legacy_path
        with pytest.raises(Exception, match="duplicate"):
            assert_no_duplicate_provider_ids_across_files(gateway_doc=gateway)
    finally:
        catalog_mod._LEGACY_INFERENCE_PATH = original


def test_unknown_provider_not_in_gateway_catalog_blocked_on_invoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "gw.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "policy_version": "test",
                "budgets": {"default": {"daily_usd_cap": "10", "monthly_usd_cap": "100"}},
                "providers": {
                    "only.internal": {
                        "kind": "INTERNAL_S3M",
                        "vendor": "s3m",
                        "enabled": True,
                        "denylisted": False,
                        "baa_executed": True,
                        "zero_data_retention": True,
                        "data_residency": ["US"],
                        "allowed_data_classes": ["SYNTHETIC"],
                        "models": {
                            "m1": {
                                "input_usd_per_mtok": "0",
                                "cached_input_usd_per_mtok": "0",
                                "output_usd_per_mtok": "0",
                                "context_window": 1024,
                                "prices_verified_on": "2025-01-01",
                            }
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("S3M_MEDX_MODEL_GATEWAY_CONFIG", str(cfg))
    policy = load_egress_policy(cfg)
    gw = MedxModelGateway(
        policy=policy,
        execution_gate=_AllowGate(),
        inference_enabled=lambda: True,
    )
    # Request explicit engine on a provider id that does not exist in catalog
    req = GatewayRequest(
        request_id="req-missing",
        tenant_id="t1",
        task_id="bench",
        purpose="clinician_review_queue",
        data_classification=DataClassification.SYNTHETIC,
        messages=[GatewayMessage(role="user", content="x")],
        preferred_engine_id="not_in_catalog",
        execution_gate_preapproved=True,
    )
    resp = gw.invoke(req)
    assert resp.status == "blocked"
    assert resp.block_reason == "no_eligible_provider"


def test_deepseek_denylisted_blocked_via_invoke_even_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    policy = load_egress_policy()
    deepseek = policy.providers.get("deepseek")
    assert deepseek is not None
    assert deepseek.denylisted

    tenant = TenantConfig("deepseek-tenant", frozenset({"US"}), frozenset({"deepseek"}))
    patched = EgressPolicy(
        policy.policy_version,
        {
            **policy.providers,
            "deepseek": replace(deepseek, enabled=True),
        },
        {"deepseek-tenant": tenant},
        policy.default_budget,
        policy.tenant_budgets,
        policy.egress_allowed_hosts,
    )

    gw = MedxModelGateway(
        policy=patched,
        execution_gate=_AllowGate(),
        inference_enabled=lambda: True,
    )
    gw.register_provider(MockProvider(provider_id="deepseek", kind=ProviderKind.EXTERNAL_API))

    req = GatewayRequest(
        request_id="req-deepseek",
        tenant_id="deepseek-tenant",
        task_id="bench",
        purpose="clinician_review_queue",
        data_classification=DataClassification.SYNTHETIC,
        messages=[GatewayMessage(role="user", content="x")],
        preferred_engine_id="deepseek-chat",
        execution_gate_preapproved=True,
        evidence_refs=[],
    )
    resp = gw.invoke(req)
    assert resp.status == "blocked"
    assert "DeepSeek" in (resp.block_reason or "") or "PRC" in (resp.block_reason or "")
