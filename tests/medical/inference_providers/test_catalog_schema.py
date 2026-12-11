"""Config schema validation for MEDX inference provider catalog."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.medical.inference_providers.catalog import (
    export_entry_json_schema,
    load_provider_catalog,
    validate_catalog_document,
)
from src.medical.inference_providers.errors import MedxProviderConfigError


_REPO = Path(__file__).resolve().parents[3]
_CATALOG = _REPO / "configs" / "medical" / "medx_model_gateway.yaml"

_EXPECTED_IDS = {
    "openai",
    "google_vertex_gemini",
    "anthropic",
    "mistral",
    "azure_foundry",
    "s3m_internal",
    "deepseek",
    "deepseek_self_hosted",
}


def test_shipped_catalog_validates() -> None:
    catalog = load_provider_catalog(path=_CATALOG)
    assert set(catalog.provider_ids()) == _EXPECTED_IDS
    for provider_id, entry in catalog.document.providers.items():
        assert entry.residency
        if entry.denylisted:
            assert entry.denylist_reason
        else:
            assert entry.adapter is not None
            assert entry.pricing.input_per_mtok_usd is None
            assert entry.pricing.output_per_mtok_usd is None


def test_all_shipped_providers_default_disabled_synthetic_only() -> None:
    catalog = load_provider_catalog(path=_CATALOG)
    for provider_id, entry in catalog.document.providers.items():
        assert entry.enabled is False, provider_id
        assert entry.allowed_data_classes == ["SYNTHETIC"], provider_id
        assert entry.baa_executed is False, provider_id


def test_denylist_entries_flagged() -> None:
    catalog = load_provider_catalog(path=_CATALOG)
    for provider_id in ("deepseek", "deepseek_self_hosted"):
        entry = catalog.get(provider_id)
        assert entry is not None
        assert entry.denylisted is True
        assert "DeepSeek" in (entry.denylist_reason or "")


def test_entry_json_schema_has_required_fields() -> None:
    schema = export_entry_json_schema()
    props = schema.get("properties") or {}
    for key in (
        "adapter",
        "enabled",
        "allowed_data_classes",
        "baa_executed",
        "zero_data_retention",
        "residency",
        "denylisted",
        "pricing",
    ):
        assert key in props


def test_invalid_denylist_without_reason_rejects() -> None:
    from src.medical.model_gateway.catalog import legacy_catalog_document

    legacy = legacy_catalog_document().model_dump(mode="python")
    legacy["providers"]["openai"]["denylisted"] = True
    legacy["providers"]["openai"]["denylist_reason"] = ""
    with pytest.raises(MedxProviderConfigError):
        validate_catalog_document({"version": 1, "domain": "medx", "providers": legacy["providers"]})
