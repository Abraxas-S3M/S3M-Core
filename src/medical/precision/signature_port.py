"""Precision signature hook (MX-20 R4) — baseline personal fit before N-of-1 learning."""

from __future__ import annotations

from typing import Protocol


class SignatureFitSource(Protocol):
    def personal_fit(self, patient_id: str, route_id: str) -> float:
        ...


class StubSignatureFitSource:
    """Placeholder until MX-20 signature engine lands on main."""

    def personal_fit(self, patient_id: str, route_id: str) -> float:
        _ = patient_id, route_id
        return 0.7
