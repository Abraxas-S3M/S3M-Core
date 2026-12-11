"""Template registry — only clinician-approved versions may power reminder bodies."""

from __future__ import annotations


from src.medical.reminders.models import ReminderTemplateVersion, TemplateApprovalStatus
from src.medical.reminders.store import ReminderStore


class TemplateRegistry:
    def __init__(self, store: ReminderStore) -> None:
        self._store = store

    def register(self, tpl: ReminderTemplateVersion) -> None:
        self._store.save_template(tpl)

    def resolve_approved(
        self, *, template_key: str, language: str
    ) -> ReminderTemplateVersion:
        candidates = self._store.list_templates_for_key(template_key)
        approved = [
            t
            for t in candidates
            if t.status == TemplateApprovalStatus.APPROVED and t.language == language
        ]
        if not approved:
            approved = [
                t
                for t in candidates
                if t.status == TemplateApprovalStatus.APPROVED and t.language == "en"
            ]
        if not approved:
            raise LookupError(f"no approved template for key={template_key}")
        return max(approved, key=lambda t: t.version)

    def render_body(self, *, template_version_id: str) -> str:
        tpl = self._store.get_template(template_version_id)
        if tpl is None:
            raise LookupError("template version missing")
        if tpl.status != TemplateApprovalStatus.APPROVED:
            raise PermissionError("template not approved for patient delivery")
        return f"DRAFT — clinician review required\n{tpl.body}"
