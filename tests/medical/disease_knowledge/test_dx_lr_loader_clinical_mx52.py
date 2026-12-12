from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.precision.dx_lr_loader import LrTableError, load_lr_table


def test_loader_refuses_draft_in_clinical_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.medical.precision.dx_lr_loader.load_regulatory_boundary_config",
        lambda *a, **k: {"mode": "clinical"},
    )
    with pytest.raises(LrTableError, match="draft_blocked"):
        load_lr_table("draft_demo_blocked_clinical")


def test_loader_allows_draft_in_synthetic_engineering() -> None:
    table = load_lr_table("draft_demo_blocked_clinical")
    assert table["status"] == "draft"
