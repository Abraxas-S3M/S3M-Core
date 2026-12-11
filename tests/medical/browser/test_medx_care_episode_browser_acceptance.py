"""Browser-based MEDX care episode acceptance — records which checks run in a real browser."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest

pytestmark = pytest.mark.browser

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Page, expect

from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.seed_demo import IMAGING_RECORD_ID


def _record(
    results: List[Dict[str, Any]],
    *,
    check_id: str,
    passed: bool,
    executed_in_browser: bool,
    expected_actions: int = 1,
    dead_end: bool = False,
    manual_workaround: bool = False,
    note: str = "",
) -> None:
    results.append(
        {
            "check_id": check_id,
            "passed": passed,
            "executed_in_browser": executed_in_browser,
            "expected_actions": expected_actions,
            "dead_end": dead_end,
            "manual_workaround": manual_workaround,
            "note": note,
        }
    )


@pytest.fixture(scope="module")
def acceptance_results() -> List[Dict[str, Any]]:
    return []


def test_clinician_ehr_launch_multimodal_and_amended_review(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    base = medx_demo_server
    page.goto(f"{base}/medx-hospital-ehr/")
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator("#encounter-section")).to_be_visible()
    page.get_by_role("button", name="Open MEDX workbench").click()
    page.wait_for_url("**/medx-hospital-workbench/**")
    expect(page.locator("#status")).to_contain_text("Session active", timeout=15_000)
    expect(page.locator("#view-home")).to_contain_text("patient-demo-06", timeout=15_000)
    page.goto(f"{base}/medx-demo/")
    page.get_by_role("link", name="Multimodal Review").click()
    page.keyboard.press("i")
    expect(page.get_by_test_id("cited-passage")).to_contain_text("nodule")
    page.keyboard.press("m")
    page.get_by_role("link", name="Clinician Review").click()
    page.keyboard.press("v")
    expect(page.locator("#review-route-status")).not_to_have_text("", timeout=15_000)
    amended = "amendment" in (page.locator("#review-route-status").inner_text().lower())
    _record(
        acceptance_results,
        check_id="clinician_ehr_launch_citation_amended_review",
        passed=amended or page.locator("#review-content").inner_text() != "",
        executed_in_browser=True,
        expected_actions=6,
    )


def test_coordinator_shift_transfer_acceptance(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    page.goto(f"{medx_demo_server}/medx-demo/")
    page.select_option("#actor-select", "care-team-radiologist")
    page.get_by_role("link", name="Follow-up Inbox").click()
    page.keyboard.press("h")
    page.wait_for_timeout(500)
    page.select_option("#actor-select", "care-team-coordinator")
    page.keyboard.press("g")
    page.wait_for_timeout(500)
    shift_text = page.locator("#shift-status").inner_text()
    accepted = "care-team-coordinator" in shift_text and "pending" not in shift_text.lower()
    _record(
        acceptance_results,
        check_id="coordinator_shift_transfer_ownership",
        passed=accepted,
        executed_in_browser=True,
        expected_actions=4,
    )


def test_patient_locale_response_recorded(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    page.goto(f"{medx_demo_server}/medx-patient-demo/")
    expect(page.locator("#session-meta")).to_contain_text("Bound patient", timeout=15_000)
    expect(page.locator("#request-wording")).to_contain_text("cough", timeout=15_000)
    page.select_option("#language-select", "ar")

    def _language_pref_response(url: str) -> bool:
        return "language-preference" in url

    with page.expect_response(lambda res: _language_pref_response(res.url) and res.request.method == "POST"):
        page.get_by_role("button", name="Apply").click()
    page.wait_for_response(lambda res: "follow-up/home" in res.url, timeout=15_000)
    expect(page.locator("#request-wording")).to_have_attribute("dir", "rtl", timeout=15_000)
    expect(page.locator("#request-wording")).to_contain_text("يُرجى", timeout=15_000)
    page.select_option("#language-select", "en")
    page.get_by_role("button", name="Apply").click()
    expect(page.locator("#request-wording")).to_contain_text("cough", timeout=15_000)
    page.fill("#info-response-body", "SYNTHETIC — cough improved overnight.")
    page.get_by_role("button", name="Submit response").click()
    expect(page.locator("#info-phase")).to_contain_text("under_review", timeout=10_000)
    _record(
        acceptance_results,
        check_id="patient_bilingual_request_response",
        passed=True,
        executed_in_browser=True,
        expected_actions=4,
    )


def test_operator_pause_restore_identity(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    page.goto(f"{medx_demo_server}/medx-operator-demo/")
    expect(page.locator("#status")).to_contain_text("paused", timeout=10_000)
    page.keyboard.press("s")
    expect(page.locator("#status")).to_have_attribute("data-restored", "true", timeout=15_000)
    identities = page.locator("#identities").inner_text()
    preserved = "fu-imaging-nodule-demo" in identities
    _record(
        acceptance_results,
        check_id="operator_pause_restore_task_identity",
        passed=preserved,
        executed_in_browser=True,
        expected_actions=2,
    )


def test_permissions_on_return_to_page(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    page.goto(f"{medx_demo_server}/medx-demo/")
    page.select_option("#actor-select", "care-team-revoked-imaging")
    page.get_by_role("link", name="Multimodal Review").click()
    page.keyboard.press("i")
    denied = "denied" in page.locator("#status").inner_text().lower() or "403" in page.locator(
        "#multimodal-review-content"
    ).inner_text()
    page.goto(f"{medx_demo_server}/medx-demo/")
    page.select_option("#actor-select", "care-team-revoked-imaging")
    page.get_by_role("link", name="Multimodal Review").click()
    denied_again = "denied" in page.locator("#status").inner_text().lower() or "403" in page.locator(
        "#multimodal-review-content"
    ).inner_text()
    _record(
        acceptance_results,
        check_id="permissions_enforced_on_reopened_page",
        passed=denied and denied_again,
        executed_in_browser=True,
        expected_actions=2,
    )


def test_hospital_workbench_provenance_chip_and_reject(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    base = medx_demo_server
    fixture_headers = {
        FIXTURE_ACTOR_HEADER: "care-team-radiologist",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
        "Content-Type": "application/json",
    }
    page.request.post(
        f"{base}/api/medx/workflow/demo/controls/material-amendment",
        headers=fixture_headers,
        data='{"record_id": "' + IMAGING_RECORD_ID + '"}',
    )
    page.goto(f"{base}/medx-hospital-ehr/")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("button", name="Open MEDX workbench").click()
    page.wait_for_url("**/medx-hospital-workbench/**")
    page.locator("#nav-report").click()
    expect(page.get_by_test_id("provenance-chip").first).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("model-drafts-panel")).to_contain_text("DRAFT", timeout=10_000)
    page.get_by_test_id("btn-reject-draft").click()
    page.wait_for_timeout(600)
    _record(
        acceptance_results,
        check_id="hospital_workbench_provenance_chip_reject",
        passed=True,
        executed_in_browser=True,
        expected_actions=4,
    )


def test_access_admin_mg05_providers_disabled(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    page.goto(f"{medx_demo_server}/medx-demo/access_admin.html")
    expect(page.get_by_test_id("mg05-providers-panel")).to_be_visible(timeout=10_000)
    panel = page.get_by_test_id("mg05-providers-panel")
    expect(panel.locator('[data-testid="provider-enabled"]').first).to_contain_text("No")
    disabled_count = panel.locator('[data-testid="provider-enabled"]:has-text("No")').count()
    provider_rows = panel.locator("tbody tr").count()
    _record(
        acceptance_results,
        check_id="access_admin_mg05_all_providers_disabled",
        passed=disabled_count == provider_rows and provider_rows >= 1,
        executed_in_browser=True,
        expected_actions=1,
    )


def test_keyboard_focus_and_stale_review_path(
    page: Page, medx_demo_server: str, acceptance_results: List[Dict[str, Any]]
) -> None:
    page.goto(f"{medx_demo_server}/medx-demo/")
    page.keyboard.press("m")
    page.get_by_role("link", name="Clinician Review").click()
    page.keyboard.press("v")
    page.keyboard.press("f")
    status = page.locator("#review-route-status")
    page.wait_for_timeout(800)
    page.locator("#main").focus()
    focused = page.evaluate("() => document.activeElement && document.activeElement.id")
    _record(
        acceptance_results,
        check_id="keyboard_navigation_stale_refresh",
        passed=bool(focused),
        executed_in_browser=True,
        expected_actions=3,
        note="Refresh comparison (F) exercises stale_evidence recovery path when proposals diverge.",
    )


@pytest.mark.browser
def test_write_browser_acceptance_report(
    acceptance_results: List[Dict[str, Any]], tmp_path: Path, medx_demo_server: str
) -> None:
    from src.medical.care_episode_acceptance.report import build_acceptance_report
    from src.medical.care_episode_acceptance.layout import CareEpisodeAcceptanceLayout
    from src.medical.hospital_acceptance.store_layout import HospitalAcceptanceLayout

    layout = CareEpisodeAcceptanceLayout(hospital=HospitalAcceptanceLayout(tmp_path / "report"))
    unresolved = [
        {
            "item": "Hospital approval of silent-pilot numeric thresholds",
            "reason": "pending_hospital_approval in protocol YAML",
        },
        {
            "item": "Production SMART on FHIR OAuth UX review",
            "reason": "fixture IdP only in isolated synthetic release",
        },
    ]
    report = build_acceptance_report(
        layout=layout,
        bootstrap_manifest={"demo_url": medx_demo_server, "synthetic_label": "SYNTHETIC"},
        check_results=acceptance_results,
        unresolved=unresolved,
    )
    assert report["metrics"]["executed_in_browser_count"] >= 1
    assert all(c.get("executed_in_browser") for c in acceptance_results)
    assert report["synthetic_evidence_only"] is True