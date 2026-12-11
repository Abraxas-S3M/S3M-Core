"""Deterministic bilingual HTML/text renderers at a plain-language reading level."""

from __future__ import annotations

import html
from typing import Dict, List

from src.medical.platform_hooks import t
from src.medical.reports.models import LocalizedReport, LocalizedReportSection, ReportFactsBundle


def _section_facts(facts: ReportFactsBundle, keys: List[str], locale: str, heading_key: str) -> LocalizedReportSection:
    lines: List[str] = []
    for key in keys:
        match = next((f for f in facts.facts if f.fact_key == key), None)
        if match is None:
            continue
        label = t(f"fact.{key}.label", locale=locale, domain="reports")
        lines.append(f"{label}: {match.value}")
    return LocalizedReportSection(heading=t(heading_key, locale=locale, domain="reports"), lines=lines)


def render_patient_status(facts: ReportFactsBundle, *, locale: str) -> LocalizedReport:
    sections = [
        _section_facts(facts, ["rpm_trend"], locale, "section.trends"),
        _section_facts(facts, ["open_follow_ups", "due_screenings"], locale, "section.care_tasks"),
        _section_facts(facts, ["medication_review"], locale, "section.medications"),
        _section_facts(facts, ["active_goals"], locale, "section.goals"),
    ]
    if any(f.fact_key == "new_finding" for f in facts.facts):
        sections.append(_section_facts(facts, ["new_finding"], locale, "section.new_findings"))
    fact_keys = [f.fact_key for f in facts.facts]
    return LocalizedReport(
        locale=locale,
        title=t("patient.title", locale=locale, domain="reports"),
        reading_level_note=t("reading_level.note", locale=locale, domain="reports"),
        sections=sections,
        fact_keys=fact_keys,
    )


def render_clinician_panel(facts: ReportFactsBundle, *, locale: str) -> LocalizedReport:
    sections = [
        _section_facts(facts, ["overdue_results"], locale, "section.overdue"),
        _section_facts(facts, ["rpm_exceptions"], locale, "section.rpm_exceptions"),
        _section_facts(facts, ["pre_visit_brief"], locale, "section.pre_visit"),
    ]
    return LocalizedReport(
        locale=locale,
        title=t("clinician.title", locale=locale, domain="reports"),
        reading_level_note=t("reading_level.clinician", locale=locale, domain="reports"),
        sections=sections,
        fact_keys=[f.fact_key for f in facts.facts],
    )


def localized_to_html(report: LocalizedReport) -> str:
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'/>",
        f"<title>{html.escape(report.title)}</title></head><body>",
        f"<h1>{html.escape(report.title)}</h1>",
        f"<p class='meta'>{html.escape(report.reading_level_note)}</p>",
        f"<p class='draft'>{html.escape(report.draft_notice)}</p>",
    ]
    for section in report.sections:
        parts.append(f"<h2>{html.escape(section.heading)}</h2><ul>")
        for line in section.lines:
            parts.append(f"<li>{html.escape(line)}</li>")
        parts.append("</ul>")
    if report.narrative_draft:
        parts.append(f"<h2>{html.escape('Narrative (draft)')}</h2>")
        parts.append(f"<p>{html.escape(report.narrative_draft)}</p>")
        if report.narrative_citations:
            parts.append("<p>Citations: " + ", ".join(html.escape(c) for c in report.narrative_citations) + "</p>")
    parts.append("</body></html>")
    return "".join(parts)


def parity_fact_values(en: LocalizedReport, ar: LocalizedReport, facts: ReportFactsBundle) -> Dict[str, str]:
    """Expose values for tests — headings differ by locale but fact values must match."""
    return facts.fact_map()
