"""Gather locale-neutral report facts from synthetic care artifacts."""

from __future__ import annotations

from typing import List, Optional

from src.medical.care_plans.service import CarePlansService
from src.medical.reports.models import ReportFact, ReportFactsBundle


def build_patient_status_facts(
    *,
    patient_id: str,
    care_plans: Optional[CarePlansService] = None,
    rpm_trend_summary: Optional[str] = None,
    open_follow_ups: Optional[int] = None,
    due_screenings: Optional[int] = None,
    medication_review_status: Optional[str] = None,
    new_clinical_finding: Optional[str] = None,
) -> ReportFactsBundle:
    """Deterministic fact assembly for patient-facing status (tests may inject values)."""
    plans_svc = care_plans or CarePlansService()
    active_goals = 0
    for cp in plans_svc._store.list_for_patient(patient_id):  # noqa: SLF001
        active_goals += sum(1 for g in cp.goals if g.lifecycle_status.value == "active")

    facts: List[ReportFact] = [
        ReportFact(
            fact_key="patient_id",
            value=patient_id,
            category="identity",
            source_ref="synthetic://patient",
        ),
        ReportFact(
            fact_key="active_goals",
            value=str(active_goals),
            category="goals",
            source_ref="care_plans://goals",
        ),
        ReportFact(
            fact_key="rpm_trend",
            value=rpm_trend_summary or "Stable synthetic RPM trend — no new alerts in window",
            category="trends",
            source_ref="rpm://trend",
            is_new_clinical_finding=bool(new_clinical_finding and "alert" in (rpm_trend_summary or "").lower()),
        ),
        ReportFact(
            fact_key="open_follow_ups",
            value=str(open_follow_ups if open_follow_ups is not None else 0),
            category="follow_up",
            source_ref="follow_up://inbox",
        ),
        ReportFact(
            fact_key="due_screenings",
            value=str(due_screenings if due_screenings is not None else 0),
            category="screening",
            source_ref="reminders://screening",
        ),
        ReportFact(
            fact_key="medication_review",
            value=medication_review_status or "Last review documented — synthetic fixture",
            category="medications",
            source_ref="pharmacy://review",
        ),
    ]
    if new_clinical_finding:
        facts.append(
            ReportFact(
                fact_key="new_finding",
                value=new_clinical_finding,
                category="findings",
                is_new_clinical_finding=True,
                source_ref="labs://synthetic",
            )
        )
    return ReportFactsBundle(facts=facts)


def build_clinician_panel_facts(
    *,
    patient_id: str,
    overdue_results: int,
    rpm_exceptions: int,
    pre_visit_note: str,
) -> ReportFactsBundle:
    return ReportFactsBundle(
        facts=[
            ReportFact(fact_key="patient_id", value=patient_id, category="identity", source_ref="synthetic://patient"),
            ReportFact(
                fact_key="overdue_results",
                value=str(overdue_results),
                category="results",
                source_ref="lab://orders",
            ),
            ReportFact(
                fact_key="rpm_exceptions",
                value=str(rpm_exceptions),
                category="rpm",
                source_ref="rpm://alerts",
                is_new_clinical_finding=rpm_exceptions > 0,
            ),
            ReportFact(
                fact_key="pre_visit_brief",
                value=pre_visit_note,
                category="brief",
                source_ref="workflow://previsit",
            ),
        ]
    )
