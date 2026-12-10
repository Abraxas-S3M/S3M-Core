"""Abraxas S3M MEDX — isolated healthcare domain (synthetic data only in Phase 1)."""

from __future__ import annotations

from typing import TYPE_CHECKING

__all__ = ["MedxOrchestrator", "get_medx_orchestrator"]

if TYPE_CHECKING:
    from src.medical.orchestrator import MedxOrchestrator


def __getattr__(name: str):  # noqa: ANN201
    if name == "MedxOrchestrator":
        from src.medical.orchestrator import MedxOrchestrator

        return MedxOrchestrator
    if name == "get_medx_orchestrator":
        from src.medical.orchestrator import get_medx_orchestrator

        return get_medx_orchestrator
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")