"""Patient status reports — approval gate and bilingual fact parity."""

from __future__ import annotations

import pytest

from src.medical.reports.models import PatientStatusGenerateRequest, ReportApprovalRequest, ReportReleaseStatus
from src.medical.reports.render import parity_fact_values
from src.medical.reports.service import ReportApprovalRequiredError, ReportsService
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN, resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _principal() -> MedxWorkflowPrincipal:
    principal = resolve_fixture_principal("demo-clinician", MEDX_FIXTURE_DEMO_TOKEN)
    assert principal is not None
    return principal


def test_bilingual_reports_share_fact_values(reports_env: ReportsService) -> None:
    report = reports_env.generate_patient_status(
        principal=_principal(),
        req=PatientStatusGenerateRequest(patient_id="syn-patient-rpt-1"),
        patient_id="syn-patient-rpt-1",
        open_follow_ups=2,
        due_screenings=1,
    )
    en = report.localized["en"]
    ar = report.localized["ar"]
    assert en.fact_keys == ar.fact_keys
    values = parity_fact_values(en, ar, report.facts)
    assert values["open_follow_ups"] == "2"
    assert values["due_screenings"] == "1"
    assert "DRAFT" in en.draft_notice


def test_new_clinical_finding_requires_approval_before_release(reports_env: ReportsService) -> None:
    report = reports_env.generate_patient_status(
        principal=_principal(),
        req=PatientStatusGenerateRequest(patient_id="syn-patient-rpt-2"),
        patient_id="syn-patient-rpt-2",
        new_clinical_finding="Synthetic elevated troponin — clinician review required",
        rpm_trend_summary="New RPM alert flagged in synthetic window",
    )
    assert report.release_status == ReportReleaseStatus.PENDING_APPROVAL
    with pytest.raises(ReportApprovalRequiredError):
        reports_env.release_patient_report(report_id=report.report_id)
    approved = reports_env.approve_patient_report(
        principal=_principal(),
        report_id=report.report_id,
        req=ReportApprovalRequest(approver_id="dr-synthetic"),
        patient_id=report.patient_id,
    )
    assert approved.release_status == ReportReleaseStatus.RELEASED
    released = reports_env.release_patient_report(report_id=report.report_id)
    assert released.release_status == ReportReleaseStatus.RELEASED
