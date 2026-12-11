"""MX-22 browser checks — precision clinician surface and patient approval gate."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.browser, pytest.mark.slow]


def test_clinician_gates_and_ceiling_line(page, medx_demo_server: str) -> None:
    page.goto(f"{medx_demo_server}/medx-demo/precision/")
    page.wait_for_selector("#routes-body")
    assert page.locator('[data-testid="gate-label"]').filter(has_text="HOLD").count() >= 1
    assert page.locator('[data-testid="gate-label"]').filter(has_text="DO NOT USE").count() >= 1
    assert page.locator(".score-bar-ceiling").count() >= 1


def test_patient_view_requires_approval(page, medx_demo_server: str) -> None:
    page.goto(f"{medx_demo_server}/medx-patient-demo/precision.html")
    page.wait_for_selector("#status")
    page.wait_for_function(
        "() => { const t = document.getElementById('status')?.textContent || ''; "
        "return t.toLowerCase().includes('approval') || t.includes('انتظار') || t.includes('موافقة'); }",
        timeout=15_000,
    )
    status = page.locator("#status").inner_text()
    assert "approval" in status.lower() or "انتظار" in status or "موافقة" in status
    page.goto(f"{medx_demo_server}/medx-demo/precision/")
    page.click("#btn-approve-patient")
    page.goto(f"{medx_demo_server}/medx-patient-demo/precision.html")
    page.wait_for_selector("#content:not([hidden])")
    assert page.locator("#content h2").count() >= 1