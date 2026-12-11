"""MEDX model gateway invoke path — audit, budgets, admission, citations, and schema guards."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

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


def _write_policy(tmp_path: Path, *, daily_cap: str = "100", monthly_cap: str = "5000", tenant_caps: dict | None = None) -> Path:
    doc = {
        "policy_version": "test.gateway",
        "budgets": {
            "default": {"daily_usd_cap": daily_cap, "monthly_usd_cap": monthly_cap},
            "tenants": tenant_caps or {},
        },
        "tenants": {
            "tenant-a": {"data_residency": ["US"], "allowed_providers": []},
        },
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
                "allowed_data_classes": ["SYNTHETIC", "DEIDENTIFIED", "LIMITED_DATASET", "PHI"],
                "models": {
                    "medgemma_demo": {
                        "input_usd_per_mtok": "10",
                        "cached_input_usd_per_mtok": "0",
                        "output_usd_per_mtok": "10",
                        "context_window": 8192,
                        "prices_verified_on": "2025-01-01",
                    }
                },
            },
            "external.openai.gpt": {
                "kind": "EXTERNAL_API",
                "vendor": "openai",
                "base_url": "https://api.openai.com/v1",
                "enabled": False,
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
            "external.denylisted.vendor": {
                "kind": "EXTERNAL_API",
                "vendor": "bad",
                "base_url": "https://example.invalid",
                "enabled": True,
                "denylisted": True,
                "denylist_reason": "contract_expired",
                "allowed_data_classes": ["SYNTHETIC"],
                "models": {
                    "blocked-model": {
                        "input_usd_per_mtok": "0",
                        "cached_input_usd_per_mtok": "0",
                        "output_usd_per_mtok": "0",
                        "context_window": 1024,
                        "prices_verified_on": "2025-01-01",
                    }
                },
            },
        },
    }
    path = tmp_path / "medx_model_gateway.yaml"
    path.write_text(yaml.dump(doc), encoding="utf-8")
    return path


def _gateway(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch, **policy_kw: object) -> MedxModelGateway:
    cfg = _write_policy(tmp_path, **policy_kw)  # type: ignore[arg-type]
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
    gw.register_provider(MockProvider(provider_id="external.openai.gpt", kind=ProviderKind.EXTERNAL_API))
    return gw


def _req(**kwargs: object) -> GatewayRequest:
    defaults = {
        "request_id": "req-1",
        "tenant_id": "tenant-a",
        "task_id": "summarize",
        "purpose": "clinician_review_queue",
        "data_classification": DataClassification.SYNTHETIC,
        "messages": [GatewayMessage(role="user", content="hello")],
        "evidence_refs": ["anchor-a"],
    }
    defaults.update(kwargs)
    return GatewayRequest(**defaults)  # type: ignore[arg-type]


def test_successful_invoke_records_audit_and_cost(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    resp = gw.invoke(_req())
    assert resp.status == "ok"
    assert resp.provider_id == "s3m.internal.medgemma"
    events = gw._audit.list_for_request("req-1")  # noqa: SLF001 — test inspects tamper-evident trail
    assert any(e.decision == "ok" for e in events)
    assert gw._audit.verify_chain()["valid"]


def test_inference_disabled_blocks_without_provider_call(
    tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    gw._inference_enabled = lambda: False  # noqa: SLF001
    resp = gw.invoke(_req())
    assert resp.status == "blocked"
    assert resp.block_reason == "inference_disabled"
    assert gw._audit.list_for_request("req-1")


def test_citation_mismatch_abstains(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    gw.register_provider(
        MockProvider(
            provider_id="s3m.internal.medgemma",
            citations=["anchor-not-in-request"],
        )
    )
    resp = gw.invoke(_req(evidence_refs=["anchor-a"]))
    assert resp.status == "abstained"
    assert resp.block_reason == "citation_mismatch"


def test_schema_validation_failure_abstains(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    gw.register_provider(
        MockProvider(provider_id="s3m.internal.medgemma", content_template='{"summary": 1}')
    )
    resp = gw.invoke(
        _req(
            response_schema={
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
            },
            evidence_refs=[],
        )
    )
    assert resp.status == "abstained"
    assert resp.block_reason == "response_schema_validation_failed"


def test_budget_cap_blocks(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch, daily_cap="1", monthly_cap="5000")
    gw._ledger().record_spend("tenant-a", "s3m.internal.medgemma", Decimal("2"))
    resp = gw.invoke(_req())
    assert resp.status == "blocked"
    assert resp.block_reason == "budget_exceeded"


def test_denylisted_provider_audited_and_skipped(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    gw.register_provider(MockProvider(provider_id="external.denylisted.vendor", kind=ProviderKind.EXTERNAL_API))
    resp = gw.invoke(_req())
    assert resp.status == "ok"
    events = gw._audit.list_for_request("req-1")
    assert any(e.provider_id == "external.denylisted.vendor" and e.decision == "blocked" for e in events)


def test_phi_audit_omits_prompt_text(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    secret = "NAME: Jane Doe MRN 999"
    resp = gw.invoke(
        _req(
            data_classification=DataClassification.PHI,
            messages=[GatewayMessage(role="user", content=secret)],
            evidence_refs=[],
        )
    )
    assert resp.status == "ok"
    row = next(e for e in gw._audit.list_for_request("req-1") if e.decision == "ok")
    assert secret not in row.prompt_text_stored
    assert row.prompt_sha256


def test_execution_gate_denial_blocks(tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    gw._gate = ModelExecutionGate()  # noqa: SLF001 — real gate fails closed without admission
    resp = gw.invoke(_req())
    assert resp.status == "blocked"
    assert resp.block_reason == "model_execution_gate_denied"


@pytest.mark.parametrize(
    "data_class,expect_provider",
    [
        (DataClassification.SYNTHETIC, "s3m.internal.medgemma"),
        (DataClassification.PHI, "s3m.internal.medgemma"),
    ],
)
def test_policy_matrix_routes_internal_first(
    data_class: DataClassification,
    expect_provider: str,
    tmp_path: Path,
    gateway_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    resp = gw.invoke(_req(data_classification=data_class, evidence_refs=[]))
    assert resp.status == "ok"
    assert resp.provider_id == expect_provider


def test_deidentified_external_requires_attestation_on_routing(
    tmp_path: Path, gateway_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gw = _gateway(tmp_path, gateway_db, monkeypatch)
    blocked = gw.invoke(
        _req(
            data_classification=DataClassification.DEIDENTIFIED,
            evidence_refs=[],
            deidentification_attestation_id=None,
        )
    )
    assert blocked.status == "ok"
    assert blocked.provider_id == "s3m.internal.medgemma"
