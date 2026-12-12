"""End-to-end PCCP change workflow with synthetic evaluation and registry updates."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from src.medical.ai_change_control.evaluation import run_synthetic_change_evaluation
from src.medical.ai_change_control.models import ChangeRequestCreate, ChangeRequestView
from src.medical.ai_change_control.prompt_templates import active_prompt_hash
from src.medical.ai_change_control.store import AiChangeControlStore
from src.medical.model_version_lock import ModelChangeRecord, build_locked_version
from src.medical.platform_hooks import append_audit
from src.medical.registry import MedxModelRegistry
from src.medical.workflow.principal import MedxWorkflowPrincipal


class AiChangeControlService:
    def __init__(self, *, store: Optional[AiChangeControlStore] = None) -> None:
        self._store = store or AiChangeControlStore()

    def propose(self, *, principal: MedxWorkflowPrincipal, body: ChangeRequestCreate) -> ChangeRequestView:
        payload: Dict[str, Any] = {
            "manifest_path": body.manifest_path,
            "prompt_template_id": body.prompt_template_id,
            "proposer": principal.actor_id,
        }
        row = self._store.create(
            kind=body.kind,
            target_ref=body.target_ref,
            description=body.description,
            payload=payload,
        )
        append_audit("ai_change_control", "change_proposed", {"change_id": row["change_id"], "kind": body.kind})
        return self._view(row)

    def run_evaluation(self, *, principal: MedxWorkflowPrincipal, change_id: str) -> ChangeRequestView:
        _ = principal
        row = self._store.get(change_id)
        if row is None:
            raise KeyError(change_id)
        result = run_synthetic_change_evaluation(
            change_id=change_id,
            kind=str(row["kind"]),
            target_ref=str(row["target_ref"]),
        )
        status = "eval_passed" if result.passed else "eval_failed"
        updated = self._store.update_status(change_id, status=status, evaluation_ref=result.evaluation_ref)
        append_audit(
            "ai_change_control",
            "change_evaluated",
            {"change_id": change_id, "evaluation_ref": result.evaluation_ref, "passed": result.passed},
        )
        updated["evaluation_scorecard"] = result.to_dict()
        return self._view(updated)

    def approve(self, *, principal: MedxWorkflowPrincipal, change_id: str) -> ChangeRequestView:
        row = self._store.get(change_id)
        if row is None:
            raise KeyError(change_id)
        if row["status"] != "eval_passed":
            raise ValueError("change_request_not_ready_for_approval")
        approval = {
            "approver": principal.actor_id,
            "approved_at": datetime.now(timezone.utc).isoformat(),
            "draft_notice": "DRAFT — clinician review required",
        }
        updated = self._store.update_status(change_id, status="approved", approval=approval)
        append_audit("ai_change_control", "change_approved", {"change_id": change_id})
        return self._view(updated)

    def apply(self, *, principal: MedxWorkflowPrincipal, change_id: str) -> ChangeRequestView:
        row = self._store.get(change_id)
        if row is None:
            raise KeyError(change_id)
        if row["status"] != "approved":
            raise ValueError("change_request_not_approved")
        if row["kind"] == "model_version":
            self._apply_model_version(row, approver=principal.actor_id)
        elif row["kind"] == "prompt_template":
            template_id = str((row.get("payload") or {}).get("prompt_template_id") or row["target_ref"])
            _ = active_prompt_hash(template_id)
        updated = self._store.update_status(change_id, status="applied", approval=row.get("approval_record"))
        append_audit("ai_change_control", "change_applied", {"change_id": change_id, "kind": row["kind"]})
        return self._view(updated)

    def get(self, change_id: str) -> ChangeRequestView:
        row = self._store.get(change_id)
        if row is None:
            raise KeyError(change_id)
        return self._view(row)

    def _apply_model_version(self, row: Dict[str, Any], *, approver: str) -> None:
        payload = row.get("payload") or {}
        manifest_path = Path(str(payload.get("manifest_path") or row["target_ref"]))
        version = build_locked_version(manifest_path, approver=approver)
        registry = MedxModelRegistry.from_config()
        previous = registry.get_locked_version(version.model_id)
        change = ModelChangeRecord(
            change_id=str(uuid.uuid4()),
            model_id=version.model_id,
            previous_version_id=previous.version_id if previous else "",
            new_version_id=version.version_id,
            change_type="model_version",
            rationale=str(row.get("description") or ""),
            approver=approver,
            recorded_at=datetime.now(timezone.utc).isoformat(),
            evaluation_ref=str(row.get("evaluation_ref") or ""),
        )
        registry.apply_locked_version(version, change)

    @staticmethod
    def _view(row: Dict[str, Any]) -> ChangeRequestView:
        return ChangeRequestView(
            change_id=str(row["change_id"]),
            kind=row["kind"],
            target_ref=str(row["target_ref"]),
            description=str(row["description"]),
            status=str(row["status"]),
            evaluation_ref=str(row.get("evaluation_ref") or ""),
            approval_record=dict(row.get("approval_record") or {}),
        )


@lru_cache(maxsize=1)
def get_ai_change_control_service() -> AiChangeControlService:
    return AiChangeControlService()
