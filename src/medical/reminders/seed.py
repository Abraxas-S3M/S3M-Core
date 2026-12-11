"""Synthetic starter templates for reminder engine demos and tests."""

from __future__ import annotations

from src.medical.reminders.models import ReminderTemplateVersion, TemplateApprovalStatus
from src.medical.reminders.service import ReminderEngine


def seed_synthetic_reminder_templates(engine: ReminderEngine) -> dict[str, str]:
    """Register approved bilingual templates; returns template_version_id by key."""
    templates = [
        ReminderTemplateVersion(
            template_version_id="tv-rpm-reading-en-1",
            template_key="rpm_reading",
            version=1,
            language="en",
            body="Please submit your remote monitoring reading today.",
            status=TemplateApprovalStatus.APPROVED,
            approver_id="clinician-synthetic",
            approved_at="2026-01-01T00:00:00+00:00",
            intended_use="synthetic_rpm_reminder",
        ),
        ReminderTemplateVersion(
            template_version_id="tv-rpm-reading-ar-1",
            template_key="rpm_reading",
            version=1,
            language="ar",
            body="يرجى تسجيل قراءة المراقبة عن بُعد اليوم.",
            status=TemplateApprovalStatus.APPROVED,
            approver_id="clinician-synthetic",
            approved_at="2026-01-01T00:00:00+00:00",
            intended_use="synthetic_rpm_reminder",
        ),
        ReminderTemplateVersion(
            template_version_id="tv-medication-en-1",
            template_key="medication_dose",
            version=1,
            language="en",
            body="Reminder to take your prescribed medication as directed.",
            status=TemplateApprovalStatus.APPROVED,
            approver_id="clinician-synthetic",
            approved_at="2026-01-01T00:00:00+00:00",
            intended_use="synthetic_medication_reminder",
        ),
    ]
    ids: dict[str, str] = {}
    for tpl in templates:
        engine.register_template(tpl)
        ids[f"{tpl.template_key}:{tpl.language}"] = tpl.template_version_id
    return ids
