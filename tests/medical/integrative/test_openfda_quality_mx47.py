"""MX-47 — supplement recall flags from openFDA food enforcement."""

from __future__ import annotations

from src.medical.integrative.quality import ProductQuality, QualityScreenResult, screen_product_quality
from src.medical.integrative.registry import Domain


def test_food_enforcement_triggers_hold() -> None:
    result, reasons = screen_product_quality(
        domain=Domain.AYURVEDIC,
        quality=ProductQuality(),
        product_name="Synthetic botanical supplement",
    )
    assert result == QualityScreenResult.HOLD
    assert any("openfda_food_enforcement" in r for r in reasons)
