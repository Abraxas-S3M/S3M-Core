"""RTL document layout expectations for MEDX static shells (MX-31)."""

from __future__ import annotations

from pathlib import Path


def test_patient_companion_index_declares_rtl_styles() -> None:
    html = (
        Path(__file__).resolve().parents[2]
        / "src/medical/workflow/static/patient/index.html"
    ).read_text(encoding="utf-8")
    assert "html[dir=\"rtl\"]" in html
    assert "../shared/medx_locale.js" in html


def test_workflow_demo_index_mounts_locale_client() -> None:
    html = (
        Path(__file__).resolve().parents[2] / "src/medical/workflow/static/index.html"
    ).read_text(encoding="utf-8")
    assert "demo-locale-select" in html
    assert "data-i18n=\"workflow.demo.title\"" in html
