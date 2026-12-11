"""MEDX model gateway egress policy — one unit test per fail-closed rule."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest
from src.medical.model_gateway.policy import (
    EgressPolicy,
    ModelPricing,
    ProviderConfig,
    TenantBudgetCaps,
    TenantConfig,
    ProviderKind,
)


def _request(
    data_classification: DataClassification,
    *,
    tenant_id: str = "tenant-a",
    attestation: str | None = None,
) -> GatewayRequest:
    return GatewayRequest(
        request_id="req-policy",
        tenant_id=tenant_id,
        task_id="summarize",
        purpose="clinician_review_queue",
        data_classification=data_classification,
        messages=[GatewayMessage(role="user", content="synthetic-only prompt body")],
        deidentification_attestation_id=attestation,
    )


def _internal(**kwargs: object) -> ProviderConfig:
    defaults = {
        "provider_id": "s3m.internal.test",
        "kind": ProviderKind.INTERNAL_S3M,
        "vendor": "s3m",
        "base_url": "",
        "models": {
            "m1": ModelPricing(
                model_id="m1",
                input_usd_per_mtok=Decimal("1"),
                cached_input_usd_per_mtok=Decimal("0"),
                output_usd_per_mtok=Decimal("1"),
                context_window=8192,
                prices_verified_on="2025-01-01",
            )
        },
        "allowed_data_classes": frozenset(DataClassification),
        "baa_executed": True,
        "zero_data_retention": True,
        "data_residency": frozenset({"US"}),
        "enabled": True,
        "denylisted": False,
        "denylist_reason": "",
    }
    defaults.update(kwargs)
    return ProviderConfig(**defaults)  # type: ignore[arg-type]


def _external(**kwargs: object) -> ProviderConfig:
    base = {"provider_id": "external.test", "kind": ProviderKind.EXTERNAL_API, "baa_executed": False, "zero_data_retention": False}
    base.update(kwargs)
    return _internal(**base)


@pytest.mark.parametrize(
    "data_class",
    [
        DataClassification.PHI,
        DataClassification.LIMITED_DATASET,
    ],
)
def test_phi_and_limited_dataset_allow_internal_only(data_class: DataClassification) -> None:
    internal = _internal()
    external = _external(baa_executed=True, zero_data_retention=True, data_residency=frozenset({"US"}))
    tenant = TenantConfig("tenant-a", frozenset({"US"}), frozenset({"external.test"}))
    req = _request(data_class)
    policy = EgressPolicy("v1", {"i": internal, "e": external}, {}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    assert policy.provider_allowed_for_data_class(internal, req, tenant) is None
    assert policy.provider_allowed_for_data_class(external, req, tenant) is None


def test_phi_external_denied_without_baa_and_zdr() -> None:
    external = _external(enabled=True, baa_executed=False, zero_data_retention=False)
    tenant = TenantConfig("tenant-a", frozenset({"US"}), frozenset())
    req = _request(DataClassification.PHI)
    policy = EgressPolicy("v1", {"e": external}, {}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    reason = policy.provider_allowed_for_data_class(external, req, tenant)
    assert reason == "external_phi_requires_baa_and_zdr"


def test_phi_external_denied_when_tenant_residency_unknown() -> None:
    external = _external(enabled=True, baa_executed=True, zero_data_retention=True)
    tenant = TenantConfig("tenant-a", frozenset(), frozenset())
    req = _request(DataClassification.PHI)
    policy = EgressPolicy("v1", {"e": external}, {}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    assert policy.provider_allowed_for_data_class(external, req, tenant) == "tenant_residency_unknown"


def test_phi_external_denied_when_residency_not_subset() -> None:
    external = _external(
        enabled=True,
        baa_executed=True,
        zero_data_retention=True,
        data_residency=frozenset({"US"}),
    )
    tenant = TenantConfig("tenant-a", frozenset({"DE"}), frozenset())
    req = _request(DataClassification.PHI)
    policy = EgressPolicy("v1", {"e": external}, {}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    assert (
        policy.provider_allowed_for_data_class(external, req, tenant)
        == "tenant_residency_not_subset_of_provider"
    )


def test_deidentified_external_requires_attestation() -> None:
    external = _external(enabled=True)
    tenant = TenantConfig("tenant-a", frozenset({"US"}), frozenset({"external.test"}))
    req = _request(DataClassification.DEIDENTIFIED, attestation=None)
    policy = EgressPolicy("v1", {"e": external}, {}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    assert policy.provider_allowed_for_data_class(external, req, tenant) == "missing_deidentification_attestation"
    req_ok = _request(DataClassification.DEIDENTIFIED, attestation="attest-123")
    assert policy.provider_allowed_for_data_class(external, req_ok, tenant) is None


def test_synthetic_may_use_any_enabled_provider() -> None:
    external = _external(enabled=True)
    tenant = TenantConfig("tenant-a", frozenset({"US"}), frozenset({"external.test"}))
    req = _request(DataClassification.SYNTHETIC)
    policy = EgressPolicy("v1", {"e": external}, {}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    assert policy.provider_allowed_for_data_class(external, req, tenant) is None


def test_denylisted_provider_never_callable() -> None:
    denied = _internal(denylisted=True, denylist_reason="vendor_incident")
    tenant = TenantConfig("tenant-a", frozenset({"US"}), frozenset())
    req = _request(DataClassification.SYNTHETIC)
    policy = EgressPolicy("v1", {"d": denied}, {}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    assert policy.provider_allowed_for_data_class(denied, req, tenant) == "vendor_incident"


def test_tenant_default_internal_only_blocks_external_without_allowlist() -> None:
    external = _external(enabled=True)
    tenant = TenantConfig("tenant-a", frozenset({"US"}), frozenset())
    assert policy_tenant_may_use(external, tenant) == "tenant_provider_not_allowlisted"


def policy_tenant_may_use(provider: ProviderConfig, tenant: TenantConfig) -> str | None:
    policy = EgressPolicy("v1", {}, {tenant.tenant_id: tenant}, TenantBudgetCaps(Decimal("0"), Decimal("0")), {})
    return policy.tenant_may_use_provider(provider, tenant)


def test_tenant_allowlist_permits_external_when_policy_allows_data() -> None:
    external = _external(enabled=True)
    tenant = TenantConfig("tenant-a", frozenset({"US"}), frozenset({"external.test"}))
    assert policy_tenant_may_use(external, tenant) is None
