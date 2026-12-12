"""MX-45 — catalog models require active version locks at the gateway."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml

from src.medical.model_gateway.audit_store import MedxModelGatewayAuditStore, ensure_gateway_audit_schema
from src.medical.model_gateway.cost_ledger import MedxModelGatewayCostLedger
from src.medical.model_gateway.gateway import MedxModelGateway
from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest, ProviderKind
from src.medical.model_gateway.policy import load_egress_policy
from src.medical.model_gateway.providers.mock import MockProvider
from src.medical.registry import MedxModelRegistry
from src.medical.task_router.execution import ModelExecutionGate


class _AllowGate(ModelExecutionGate):
    def try_execute(self, model_id: str) -> bool:
        return True


@pytest.fixture
def gateway_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "medx_gateway.db"
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    from src.medical.workflow.db import reset_connection_cache

    reset_connection_cache()
    ensure_gateway_audit_schema(sqlite3.connect(str(db)))
    yield db
    reset_connection_cache()


def _write_policy(tmp_path: Path) -> Path:
    doc = {
        "policy_version": "test.mx45.lock",
        "budgets": {"default": {"daily_usd_cap": "100", "monthly_usd_cap": "5000"}, "tenants": {}},
        "tenants": {"tenant-a": {"data_residency": ["US"], "allowed_providers": []}},
        "providers": {
            "s3m.internal.medgemma": {
                "kind": "INTERNAL_S3M",
                "vendor": "s3m",
                "base_url": "",
                "enabled": True,
                "denylisted": False,
                "baa_executed": True,
                "zero_data_retention": True,
                "data_residency": ["US"],
                "allowed_data_classes": ["SYNTHETIC"],
                "models": {
                    "medgemma_2_e4b": {
                        "input_usd_per_mtok": "1",
                        "cached_input_usd_per_mtok": "0",
                        "output_usd_per_mtok": "1",
                        "context_window": 8192,
                        "prices_verified_on": "2025-01-01",
                    }
                },
            }
        },
    }
    path = tmp_path / "medx_model_gateway.yaml"
    path.write_text(yaml.dump(doc), encoding="utf-8")
    return path


def test_catalog_model_with_lock_invokes_ok(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _write_policy(tmp_path)
    monkeypatch.setenv("S3M_MEDX_MODEL_GATEWAY_CONFIG", str(cfg))
    policy = load_egress_policy(cfg)
    audit = MedxModelGatewayAuditStore()
    ledger = MedxModelGatewayCostLedger(audit.connection, policy)
    gw = MedxModelGateway(
        policy=policy,
        audit_store=audit,
        cost_ledger=ledger,
        execution_gate=_AllowGate(),
        inference_enabled=lambda: True,
    )
    gw.register_provider(MockProvider(provider_id="s3m.internal.medgemma", kind=ProviderKind.INTERNAL_S3M))
    req = GatewayRequest(
        request_id="mx45-lock-ok",
        tenant_id="tenant-a",
        task_id="summarize",
        purpose="synthetic",
        data_classification=DataClassification.SYNTHETIC,
        messages=[GatewayMessage(role="user", content="synthetic case")],
    )
    resp = gw.invoke(req)
    assert resp.status == "ok"
    assert MedxModelRegistry.from_config().get_locked_version("medgemma_2_e4b") is not None


def test_catalog_model_without_lock_is_blocked(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _write_policy(tmp_path)
    monkeypatch.setenv("S3M_MEDX_MODEL_GATEWAY_CONFIG", str(cfg))
    from src.medical.model_version_lock import InMemoryVersionLockStore

    policy = load_egress_policy(cfg)
    audit = MedxModelGatewayAuditStore()
    ledger = MedxModelGatewayCostLedger(audit.connection, policy)
    gw = MedxModelGateway(
        policy=policy,
        audit_store=audit,
        cost_ledger=ledger,
        execution_gate=_AllowGate(),
        inference_enabled=lambda: True,
    )
    locked_registry = MedxModelRegistry.from_config()
    locked_registry._lock_store = InMemoryVersionLockStore(active={}, versions={}, changes=[])
    locked_registry.active_locks = {}
    gw._registry = locked_registry
    gw.register_provider(MockProvider(provider_id="s3m.internal.medgemma", kind=ProviderKind.INTERNAL_S3M))
    req = GatewayRequest(
        request_id="mx45-lock-deny",
        tenant_id="tenant-a",
        task_id="summarize",
        purpose="synthetic",
        data_classification=DataClassification.SYNTHETIC,
        messages=[GatewayMessage(role="user", content="synthetic case")],
    )
    resp = gw.invoke(req)
    assert resp.status == "blocked"
    assert resp.block_reason == "model_version_not_locked"
