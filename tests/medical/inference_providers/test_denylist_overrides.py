"""Denylisted MEDX inference providers must stay non-invokable under overrides."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.medical.inference_providers.catalog import load_provider_catalog
from src.medical.inference_providers.errors import MedxProviderDenylisted, MedxProviderDisabled
from src.medical.inference_providers.registry import MedxInferenceProviderRegistry
from src.medical.inference_providers.transport import HttpRequest, HttpResponse

_REPO = Path(__file__).resolve().parents[3]
_CATALOG = _REPO / "configs" / "medical" / "medx_model_gateway.yaml"


def _noop_transport(request: HttpRequest) -> HttpResponse:
    del request
    return HttpResponse(status=200, body=b"{}")


def test_denylist_not_cleared_by_env_enabled_flag() -> None:
    catalog = load_provider_catalog(
        path=_CATALOG,
        environ={"MEDX_INFERENCE_PROVIDER_DEEPSEEK_ENABLED": "true"},
    )
    entry = catalog.get("deepseek")
    assert entry is not None
    assert entry.enabled is False
    registry = MedxInferenceProviderRegistry(catalog, transport=_noop_transport)
    with pytest.raises(MedxProviderDenylisted):
        registry.assert_invocable("deepseek")


def test_denylist_not_cleared_by_tenant_overlay(tmp_path: Path) -> None:
    overlay = {
        "providers": {
            "deepseek": {"enabled": True, "denylisted": False, "denylist_reason": ""},
            "deepseek_self_hosted": {"enabled": True},
        }
    }
    overlay_path = tmp_path / "tenant_overlay.yaml"
    overlay_path.write_text(yaml.safe_dump(overlay), encoding="utf-8")

    catalog = load_provider_catalog(path=_CATALOG, tenant_overlay_path=overlay_path)
    assert catalog.get("deepseek") is not None
    assert catalog.get("deepseek").denylisted is True

    registry = MedxInferenceProviderRegistry(catalog, transport=_noop_transport)
    with pytest.raises(MedxProviderDenylisted):
        registry.assert_invocable("deepseek")
    with pytest.raises(MedxProviderDenylisted):
        registry.assert_invocable("deepseek_self_hosted")


def test_enabled_true_in_shipped_yaml_still_blocked_when_denylisted() -> None:
    from src.medical.inference_providers.catalog import validate_catalog_document, MedxProviderCatalog
    from src.medical.model_gateway.catalog import legacy_catalog_document

    legacy = legacy_catalog_document().model_dump(mode="python")
    legacy["providers"]["deepseek"]["enabled"] = True
    patched = validate_catalog_document({"version": 1, "domain": "medx", "providers": legacy["providers"]})
    catalog = MedxProviderCatalog(document=patched, source_path=_CATALOG)
    assert catalog.get("deepseek").enabled is True
    registry = MedxInferenceProviderRegistry(catalog, transport=_noop_transport)
    with pytest.raises(MedxProviderDenylisted):
        registry.build_adapter("deepseek")


def test_non_denylisted_respects_env_enable() -> None:
    catalog_enabled = load_provider_catalog(
        path=_CATALOG,
        environ={"MEDX_INFERENCE_PROVIDER_OPENAI_ENABLED": "true"},
    )
    entry = catalog_enabled.get("openai")
    assert entry is not None
    assert entry.enabled is True
    registry = MedxInferenceProviderRegistry(catalog_enabled, transport=_noop_transport)
    registry.assert_invocable("openai")


def test_disabled_non_denylisted_raises_disabled() -> None:
    catalog = load_provider_catalog(path=_CATALOG)
    registry = MedxInferenceProviderRegistry(catalog, transport=_noop_transport)
    with pytest.raises(MedxProviderDisabled):
        registry.assert_invocable("openai")
