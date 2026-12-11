"""Report generation with approval gate and commander k-anonymity."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, List, Optional
from uuid import uuid4

from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.reports.facts import build_clinician_panel_facts, build_patient_status_facts
from src.medical.reports.k_anonymity import apply_k_anonymity
from src.medical.reports.models import (
    ExecutiveReportRequest,
    PatientStatusGenerateRequest,
    ReportApprovalRequest,
    ReportKind,
    ReportReleaseStatus,
    StoredReport,
)
from src.medical.reports.render import localized_to_html, render_clinician_panel, render_patient_status
from src.medical.reports.store import ReportsStore


class ReportApprovalRequiredError(Exception):
    """Patient-visible release blocked until clinician approves new findings."""


class ReportsService:
    def __init__(self, *, store: Optional[ReportsStore] = None) -> None:
        self._store = store or ReportsStore()

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _draft_narrative(self, facts, *, enabled: bool) -> tuple[Optional[str], List[str]]:
        if not enabled:
            return None, []
        citations = [f.source_ref for f in facts.facts if f.source_ref]
        text = " ".join(f"{f.fact_key}={f.value}" for f in facts.facts[:4])
        return f"{t('narrative.prefix', locale='en', domain='reports')} {text}", citations

    @require_consent(category="clinical", purpose="care_coordination")
    def generate_patient_status(
        self,
        *,
        principal,
        req: PatientStatusGenerateRequest,
        patient_id: Optional[str] = None,
        new_clinical_finding: Optional[str] = None,
        **fact_overrides: Any,
    ) -> StoredReport:
        _ = patient_id or req.patient_id
        facts = build_patient_status_facts(
            patient_id=req.patient_id,
            new_clinical_finding=new_clinical_finding,
            **{k: v for k, v in fact_overrides.items() if v is not None},
        )
        release = (
            ReportReleaseStatus.PENDING_APPROVAL
            if facts.has_new_clinical_findings()
            else ReportReleaseStatus.DRAFT
        )
        en = render_patient_status(facts, locale="en")
        ar = render_patient_status(facts, locale="ar")
        narrative, cites = self._draft_narrative(facts, enabled=req.include_narrative_draft)
        if narrative:
            en.narrative_draft = narrative
            en.narrative_citations = cites
            ar.narrative_draft = narrative
            ar.narrative_citations = cites
        report = StoredReport(
            report_id=f"rpt-{uuid4().hex[:12]}",
            kind=ReportKind.PATIENT_STATUS,
            patient_id=req.patient_id,
            release_status=release,
            created_at=self._now_iso(),
            facts=facts,
            localized={"en": en, "ar": ar},
            html_en=localized_to_html(en),
            html_ar=localized_to_html(ar),
        )
        self._store.save(report)
        append_audit(
            "reports",
            "patient_status_generated",
            {
                "report_id": report.report_id,
                "patient_id": req.patient_id,
                "release_status": release.value,
                "new_findings": facts.has_new_clinical_findings(),
            },
        )
        return report

    @require_consent(category="clinical", purpose="care_coordination")
    def approve_patient_report(
        self,
        *,
        principal,
        report_id: str,
        req: ReportApprovalRequest,
        patient_id: Optional[str] = None,
    ) -> StoredReport:
        report = self._store.get(report_id)
        if report is None:
            raise KeyError(report_id)
        _ = patient_id or report.patient_id
        if report.kind != ReportKind.PATIENT_STATUS:
            raise ValueError("not_a_patient_status_report")
        if report.release_status == ReportReleaseStatus.RELEASED:
            return report
        if report.facts.has_new_clinical_findings() and report.release_status != ReportReleaseStatus.PENDING_APPROVAL:
            raise ReportApprovalRequiredError("new_findings_require_pending_state")
        report.release_status = ReportReleaseStatus.RELEASED
        report.approved_by = req.approver_id
        report.approved_at = self._now_iso()
        self._store.save(report)
        append_audit(
            "reports",
            "patient_status_approved",
            {"report_id": report_id, "approver_id": req.approver_id},
        )
        return report

    def release_patient_report(self, *, report_id: str) -> StoredReport:
        report = self._store.get(report_id)
        if report is None:
            raise KeyError(report_id)
        if report.facts.has_new_clinical_findings() and report.release_status != ReportReleaseStatus.RELEASED:
            raise ReportApprovalRequiredError("clinician_approval_required_before_release")
        if not report.facts.has_new_clinical_findings() and report.release_status == ReportReleaseStatus.DRAFT:
            report.release_status = ReportReleaseStatus.RELEASED
            self._store.save(report)
        return report

    @require_consent(category="clinical", purpose="care_coordination")
    def generate_clinician_panel(
        self,
        *,
        principal,
        patient_id: str,
        overdue_results: int = 0,
        rpm_exceptions: int = 0,
        pre_visit_note: str = "Synthetic pre-visit brief — review open obligations before encounter.",
        patient_ref: Optional[str] = None,
    ) -> StoredReport:
        _ = patient_ref or patient_id
        facts = build_clinician_panel_facts(
            patient_id=patient_id,
            overdue_results=overdue_results,
            rpm_exceptions=rpm_exceptions,
            pre_visit_note=pre_visit_note,
        )
        en = render_clinician_panel(facts, locale="en")
        ar = render_clinician_panel(facts, locale="ar")
        report = StoredReport(
            report_id=f"rpt-{uuid4().hex[:12]}",
            kind=ReportKind.CLINICIAN_PANEL,
            patient_id=patient_id,
            release_status=ReportReleaseStatus.RELEASED,
            created_at=self._now_iso(),
            facts=facts,
            localized={"en": en, "ar": ar},
            html_en=localized_to_html(en),
            html_ar=localized_to_html(ar),
        )
        self._store.save(report)
        append_audit("reports", "clinician_panel_generated", {"report_id": report.report_id, "patient_id": patient_id})
        return report

    @require_consent(category="clinical", purpose="care_coordination")
    def generate_executive_report(
        self, *, principal, req: ExecutiveReportRequest, patient_ref: str = "synthetic-cohort"
    ) -> StoredReport:
        _ = patient_ref
        rows = req.unit_buckets
        if not rows:
            rows = [
                {"unit": "Alpha", "condition": "hypertension", "count": 42},
                {"unit": "Bravo", "condition": "hypertension", "count": 8},
                {"unit": "Charlie", "condition": "diabetes", "count": 15},
            ]
        published, suppressed = apply_k_anonymity(rows)
        facts_key = "executive_cells"
        from src.medical.reports.models import ReportFact, ReportFactsBundle

        facts = ReportFactsBundle(
            facts=[
                ReportFact(
                    fact_key=facts_key,
                    value=str(len(published)),
                    category="aggregate",
                    source_ref="cohort://synthetic",
                )
            ]
        )
        en = render_clinician_panel(
            ReportFactsBundle(
                facts=[
                    ReportFact(
                        fact_key="pre_visit_brief",
                        value=f"Cohort {req.cohort_key}: {len(suppressed)} cells suppressed",
                        category="brief",
                        source_ref="aggregate://command",
                    )
                ]
            ),
            locale="en",
        )
        ar = render_clinician_panel(
            ReportFactsBundle(
                facts=[
                    ReportFact(
                        fact_key="pre_visit_brief",
                        value=f"الفوج {req.cohort_key}: تم إخفاء {len(suppressed)} خلايا",
                        category="brief",
                        source_ref="aggregate://command",
                    )
                ]
            ),
            locale="ar",
        )
        report = StoredReport(
            report_id=f"rpt-{uuid4().hex[:12]}",
            kind=ReportKind.EXECUTIVE,
            cohort_key=req.cohort_key,
            release_status=ReportReleaseStatus.RELEASED,
            created_at=self._now_iso(),
            facts=facts,
            localized={"en": en, "ar": ar},
            html_en=localized_to_html(en),
            html_ar=localized_to_html(ar),
            suppressed_cells=suppressed,
        )
        report_dict_extra = {"aggregate_rows": published}
        self._store.save(report)
        append_audit(
            "reports",
            "executive_report_generated",
            {
                "report_id": report.report_id,
                "cohort_key": req.cohort_key,
                "suppressed": suppressed,
                "rows": report_dict_extra["aggregate_rows"],
            },
        )
        return report

    def get_report(self, report_id: str) -> Optional[StoredReport]:
        return self._store.get(report_id)


@lru_cache(maxsize=1)
def get_reports_service() -> ReportsService:
    path = (os.environ.get("S3M_MEDX_REPORTS_DB") or "").strip()
    return ReportsService(store=ReportsStore(path or ":memory:"))


def reset_reports_service_cache() -> None:
    if hasattr(get_reports_service, "cache_clear"):
        get_reports_service.cache_clear()
