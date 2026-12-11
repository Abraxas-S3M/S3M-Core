"""Gateway blocks external DEIDENTIFIED egress without valid attestation (MG-01)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml

from src.medical.deid.attestation import DeidAttestationStore
from src.medical.deid.models import DeidAttestation, DeidMethod, ResidualRiskCheck
from src.medical.model_gateway.deid_attestation import (
    compute_gateway_payload_sha256,
    reset_deid_attestation_store_cache,
)
from src.medical.model_gateway.audit_store import MedxModelGatewayAuditStore, ensure_gateway_audit_schema
from src.medical.model_gateway.cost_ledger import MedxModelGatewayCostLedger
from src.medical.model_gateway.gateway import MedxModelGateway
from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest
from src.medical.model_gateway.policy import load_egress_policy
from src.medical.model_gateway.providers.mock import MockProvider
from src.medical.model_gateway.models import ProviderKind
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


def _policy(tmp_path: Path) -> Path:
    doc = {
        "policy_version": "test.gateway.deid",
        "budgets": {"default": {"daily_usd_cap": "100", "monthly_usd_cap": "5000"}, "tenants": {}},
        "tenants": {
            "tenant-a": {"data_residency": ["US"], "allowed_providers": ["external.openai.gpt"]},
        },
        "providers": {
            "s3m.internal.medgemma": {
                "kind": "INTERNAL_S3M",
                "enabled": True,
                "denylisted": False,
                "baa_executed": True,
                "zero_data_retention": True,
                "data_residency": ["US"],
                "allowed_data_classes": ["SYNTHETIC", "DEIDENTIFIED"],
                "models": {
                    "medgemma_demo": {
                        "input_usd_per_mtok": "1",
                        "cached_input_usd_per_mtok": "0",
                        "output_usd_per_mtok": "1",
                        "context_window": 8192,
                        "prices_verified_on": "2025-01-01",
                    }
                },
            },
            "external.openai.gpt": {
                "kind": "EXTERNAL_API",
                "enabled": True,
                "denylisted": False,
                "baa_executed": True,
                "zero_data_retention": True,
                "data_residency": ["US"],
                "allowed_data_classes": ["SYNTHETIC", "DEIDENTIFIED"],
                "models": {
                    "gpt-4.1-mini": {
                        "input_usd_per_mtok": "1",
                        "cached_input_usd_per_mtok": "0",
                        "output_usd_per_mtok": "1",
                        "context_window": 8192,
                        "prices_verified_on": "2025-01-01",
                    }
                },
            },
        },
    }
    path = tmp_path / "gateway.yaml"
    path.write_text(yaml.dump(doc), encoding="utf-8")
    return path


def test_gateway_rejects_invalid_deid_attestation(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _policy(tmp_path)
    deid_db = tmp_path / "deid.db"
    monkeypatch.setenv("S3M_MEDX_MODEL_GATEWAY_CONFIG", str(cfg))
    monkeypatch.setenv("S3M_MEDX_DEID_ATTESTATION_DB", str(deid_db))
    reset_deid_attestation_store_cache()

    policy = load_egress_policy(cfg)
    gw = MedxModelGateway(
        policy=policy,
        audit_store=MedxModelGatewayAuditStore(),
        cost_ledger=MedxModelGatewayCostLedger(MedxModelGatewayAuditStore().connection, policy),
        execution_gate=_AllowGate(),
        inference_enabled=lambda: True,
    )
    gw.register_provider(MockProvider(provider_id="external.openai.gpt", kind=ProviderKind.EXTERNAL_API))

    messages = [GatewayMessage(role="user", content="De-identified synthetic summary.")]
    req = GatewayRequest(
        request_id="req-deid-1",
        tenant_id="tenant-a",
        task_id="summarize",
        purpose="research",
        data_classification=DataClassification.DEIDENTIFIED,
        messages=messages,
        evidence_refs=[],
        preferred_engine_id="gpt-4.1-mini",
        deidentification_attestation_id="missing-attestation",
    )
    blocked = gw.invoke(req)
    assert blocked.status == "blocked"
    assert blocked.block_reason == "invalid_deidentification_attestation"


def test_gateway_accepts_matching_attestation(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _policy(tmp_path)
    deid_db = tmp_path / "deid.db"
    monkeypatch.setenv("S3M_MEDX_MODEL_GATEWAY_CONFIG", str(cfg))
    monkeypatch.setenv("S3M_MEDX_DEID_ATTESTATION_DB", str(deid_db))
    reset_deid_attestation_store_cache()

    messages = [GatewayMessage(role="user", content="De-identified synthetic summary.")]
    payload_sha = compute_gateway_payload_sha256(messages)
    store = DeidAttestationStore(str(deid_db))
    att_id = "deid-gateway-ok"
    store.append(
        DeidAttestation(
            attestation_id=att_id,
            method=DeidMethod.SAFE_HARBOR,
            tool_versions={"presidio": "test"},
            config_sha256="d" * 64,
            input_sha256="e" * 64,
            output_sha256=payload_sha,
            residual_risk_checks=ResidualRiskCheck(passed=True),
            created_at="2026-01-01T00:00:00Z",
        )
    )

    policy = load_egress_policy(cfg)
    gw = MedxModelGateway(
        policy=policy,
        audit_store=MedxModelGatewayAuditStore(),
        cost_ledger=MedxModelGatewayCostLedger(MedxModelGatewayAuditStore().connection, policy),
        execution_gate=_AllowGate(),
        inference_enabled=lambda: True,
    )
    gw.register_provider(MockProvider(provider_id="external.openai.gpt", kind=ProviderKind.EXTERNAL_API))

    req = GatewayRequest(
        request_id="req-deid-2",
        tenant_id="tenant-a",
        task_id="summarize",
        purpose="research",
        data_classification=DataClassification.DEIDENTIFIED,
        messages=messages,
        evidence_refs=[],
        preferred_engine_id="gpt-4.1-mini",
        deidentification_attestation_id=att_id,
        deidentified_payload_sha256=payload_sha,
    )
    resp = gw.invoke(req)
    assert resp.status == "ok"
    assert resp.provider_id == "external.openai.gpt"
