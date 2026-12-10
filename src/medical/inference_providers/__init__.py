"""MEDX inference provider catalog — config-driven LLM backends for synthetic benchmarking."""

from typing import TYPE_CHECKING

from src.medical.inference_providers.catalog import (
    MedxProviderCatalog,
    load_provider_catalog,
    reset_provider_catalog_cache,
)
from src.medical.inference_providers.errors import (
    MedxProviderConfigError,
    MedxProviderDataClassDenied,
    MedxProviderDenylisted,
    MedxProviderDisabled,
)

if TYPE_CHECKING:
    from src.medical.inference_providers.registry import MedxInferenceProviderRegistry

__all__ = [
    "MedxInferenceProviderRegistry",
    "MedxProviderCatalog",
    "MedxProviderConfigError",
    "MedxProviderDataClassDenied",
    "MedxProviderDenylisted",
    "MedxProviderDisabled",
    "load_provider_catalog",
    "reset_provider_catalog_cache",
]


def __getattr__(name: str):  # PEP 562 lazy export
    if name == "MedxInferenceProviderRegistry":
        from src.medical.inference_providers.registry import MedxInferenceProviderRegistry

        return MedxInferenceProviderRegistry
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")