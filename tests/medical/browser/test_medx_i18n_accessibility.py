"""WCAG 2.2 AA axe-core checks on key MEDX bilingual pages (MX-31)."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

pytestmark = [pytest.mark.browser, pytest.mark.slow]

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Page, expect

_AXE_GZ = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "a11y" / "axe.min.js.gz"


def _run_axe(page: Page) -> list[dict]:
    assert _AXE_GZ.is_file(), "vendored axe.min.js.gz required for offline browser tests"
    source = gzip.decompress(_AXE_GZ.read_bytes()).decode("utf-8")
    page.add_script_tag(content=source)
    results = page.evaluate(
        """async () => {
        const res = await window.axe.run(document, {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag22aa"] },
        });
        return res.violations;
      }"""
    )
    return list(results or [])


@pytest.mark.browser
def test_patient_demo_axe_zero_violations(page: Page, medx_demo_server: str) -> None:
    page.add_init_script("localStorage.setItem('medx_locale', 'en');")
    page.goto(f"{medx_demo_server}/medx-patient-demo/")
    expect(page.locator("#session-meta")).to_contain_text("medx-companion-demo-binding", timeout=15_000)
    violations = _run_axe(page)
    assert violations == [], [v.get("id") for v in violations][:5]


@pytest.mark.browser
def test_workflow_demo_rtl_snapshot(page: Page, medx_demo_server: str) -> None:
    page.goto(f"{medx_demo_server}/medx-demo/")
    page.select_option("#demo-locale-select", "ar")
    expect(page.locator("html")).to_have_attribute("dir", "rtl", timeout=10_000)
    title = page.locator("h1").first.inner_text()
    assert title  # Arabic catalog applied
    violations = _run_axe(page)
    assert violations == [], [v.get("id") for v in violations][:5]