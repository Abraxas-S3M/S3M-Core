"""WCAG 2.2 AA axe-core checks on key MEDX bilingual pages (MX-31)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = [pytest.mark.browser, pytest.mark.slow]

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Page, expect

_AXE = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "a11y" / "axe.min.js"


def _run_axe(page: Page) -> list[dict]:
    assert _AXE.is_file(), "vendored axe.min.js required for offline browser tests"
    page.add_script_tag(path=str(_AXE))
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
    page.goto(f"{medx_demo_server}/medx-patient-demo/")
    expect(page.locator("#session-meta")).to_contain_text("Bound patient", timeout=15_000)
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