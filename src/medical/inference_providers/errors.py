"""MEDX inference provider gate errors — fail closed for policy and denylist."""

from __future__ import annotations


class MedxProviderError(Exception):
    """Base class for MEDX provider resolution failures."""


class MedxProviderConfigError(MedxProviderError):
    """Catalog or entry failed schema validation."""


class MedxProviderDenylisted(MedxProviderError):
    def __init__(self, provider_id: str, reason: str) -> None:
        self.provider_id = provider_id
        self.reason = reason
        super().__init__(f"provider {provider_id!r} is denylisted: {reason}")


class MedxProviderDisabled(MedxProviderError):
    def __init__(self, provider_id: str) -> None:
        self.provider_id = provider_id
        super().__init__(f"provider {provider_id!r} is disabled")


class MedxProviderDataClassDenied(MedxProviderError):
    def __init__(self, provider_id: str, data_class: str, allowed: tuple[str, ...]) -> None:
        self.provider_id = provider_id
        self.data_class = data_class
        self.allowed = allowed
        super().__init__(
            f"provider {provider_id!r} does not allow data class {data_class!r}; "
            f"allowed={list(allowed)}"
        )