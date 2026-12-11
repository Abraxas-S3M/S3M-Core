"""Workbench/admin UI strings load from catalogs (MX-31)."""

from __future__ import annotations

from src.medical.i18n import clear_i18n_cache
from src.medical.model_governance.locale import access_admin_ui_strings, workbench_ui_strings


def test_workbench_strings_arabic_draft_banner() -> None:
    clear_i18n_cache()
    ui = workbench_ui_strings("ar")
    assert "مسودة" in ui["draft_banner"]


def test_access_admin_strings_use_catalog() -> None:
    clear_i18n_cache()
    ui = access_admin_ui_strings("en")
    assert ui["model_providers_heading"].startswith("Model providers")
