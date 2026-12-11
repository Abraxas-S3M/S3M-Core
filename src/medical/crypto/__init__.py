"""MEDX crypto-agility layer (MX-28) — PQ-ready envelopes for synthetic health data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.medical.crypto.algorithms import MedxCryptoSuite

__all__ = ["MedxCryptoSuite", "MedxCryptoService"]

if TYPE_CHECKING:
    from src.medical.crypto.service import MedxCryptoService


def __getattr__(name: str) -> object:
    if name == "MedxCryptoService":
        from src.medical.crypto.service import MedxCryptoService

        return MedxCryptoService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
