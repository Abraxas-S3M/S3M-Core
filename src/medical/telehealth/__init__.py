"""MEDX telehealth — virtual visits launched from the Patient Evidence Twin (synthetic fixtures only)."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.medical.telehealth.service import TelehealthService

__all__ = ["TelehealthService", "get_telehealth_service"]


def __getattr__(name: str):
    if name in {"TelehealthService", "get_telehealth_service"}:
        from src.medical.telehealth.service import TelehealthService, get_telehealth_service

        return {"TelehealthService": TelehealthService, "get_telehealth_service": get_telehealth_service}[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
