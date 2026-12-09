"""Typed follow-up workflow commands for MEDX synthetic inbox."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.follow_up.errors import FollowUpError, InvalidActionError, NotFoundError
from src.medical.follow_up.models import FindingRecord, FollowUpResult, ImpactKind, ImpactRecord
from src.medical.follow_up.service import FollowUpInboxService


class FollowUpWorkflowRouter:
    """Routes validated action requests to the follow-up inbox service."""

    def __init__(self, service: FollowUpInboxService) -> None:
        self._service = service

    def dispatch(self, request: Dict[str, Any]) -> Dict[str, Any]:
        action = str(request.get("action", "")).strip().lower()
        try:
            if action == "seed_finding":
                finding = FindingRecord(
                    finding_id=str(request["finding_id"]),
                    patient_id=str(request["patient_id"]),
                    finding_type=str(request["finding_type"]),
                    conclusion=str(request["conclusion"]),
                    revision=int(request.get("revision", 1)),
                    recommendation=str(request.get("recommendation", "")),
                )
                self._service.seed_finding(finding)
                obligation = self._service.ensure_obligation(
                    finding_id=finding.finding_id,
                    owner_id=str(request["owner_id"]),
                )
                return {"ok": True, "finding": finding.to_dict(), "obligation": obligation.to_dict()}

            if action == "record_impact":
                impact = ImpactRecord(
                    impact_id=str(request["impact_id"]),
                    finding_id=str(request["finding_id"]),
                    patient_id=str(request["patient_id"]),
                    kind=ImpactKind(str(request["kind"])),
                    finding_revision=int(request["finding_revision"]),
                    summary=str(request.get("summary", "")),
                    prior_conclusion=request.get("prior_conclusion"),
                    new_conclusion=request.get("new_conclusion"),
                    corrected_result_id=request.get("corrected_result_id"),
                    corrected_result_version=request.get("corrected_result_version"),
                )
                return {"ok": True, **self._service.record_impact(impact)}

            if action == "register_result":
                result = FollowUpResult(
                    result_id=str(request["result_id"]),
                    patient_id=str(request["patient_id"]),
                    finding_id=str(request["finding_id"]),
                    result_version=int(request["result_version"]),
                    kind=str(request["kind"]),
                    summary=str(request.get("summary", "")),
                    withdrawn=bool(request.get("withdrawn", False)),
                )
                return {"ok": True, "result": self._service.register_result(result)}

            obligation_id = str(request["obligation_id"])
            actor_id = str(request["actor_id"])
            command_key = str(request["command_key"])
            expected_revision = int(request["expected_revision"])

            if action == "acknowledge":
                return {
                    "ok": True,
                    "obligation": self._service.acknowledge(
                        obligation_id=obligation_id,
                        actor_id=actor_id,
                        expected_revision=expected_revision,
                        command_key=command_key,
                    ),
                }
            if action == "propose_transfer":
                return {
                    "ok": True,
                    "obligation": self._service.propose_transfer(
                        obligation_id=obligation_id,
                        actor_id=actor_id,
                        proposed_owner_id=str(request["proposed_owner_id"]),
                        expected_revision=expected_revision,
                        command_key=command_key,
                    ),
                }
            if action == "accept_transfer":
                return {
                    "ok": True,
                    "obligation": self._service.accept_transfer(
                        obligation_id=obligation_id,
                        actor_id=actor_id,
                        role=str(request.get("role", "clinician")),
                        expected_revision=expected_revision,
                        command_key=command_key,
                    ),
                }
            if action == "cancel_transfer":
                return {
                    "ok": True,
                    "obligation": self._service.cancel_transfer(
                        obligation_id=obligation_id,
                        actor_id=actor_id,
                        expected_revision=expected_revision,
                        command_key=command_key,
                    ),
                }
            if action == "result_arrival":
                return {
                    "ok": True,
                    "obligation": self._service.record_result_arrival(
                        obligation_id=obligation_id,
                        actor_id=actor_id,
                        result_id=str(request["result_id"]),
                        result_version=int(request["result_version"]),
                        expected_revision=expected_revision,
                        command_key=command_key,
                    ),
                }
            if action == "result_review":
                return {
                    "ok": True,
                    "obligation": self._service.record_result_review(
                        obligation_id=obligation_id,
                        actor_id=actor_id,
                        result_id=str(request["result_id"]),
                        result_version=int(request["result_version"]),
                        review_id=str(request["review_id"]),
                        expected_revision=expected_revision,
                        command_key=command_key,
                    ),
                }
            if action == "close":
                return {
                    "ok": True,
                    "obligation": self._service.close_obligation(
                        obligation_id=obligation_id,
                        actor_id=actor_id,
                        result_id=str(request["result_id"]),
                        result_version=int(request["result_version"]),
                        review_id=str(request["review_id"]),
                        expected_revision=expected_revision,
                        command_key=command_key,
                    ),
                }
            if action == "reconcile":
                return {"ok": True, "processed": self._service.reconcile_pending()}
            raise InvalidActionError(f"unknown action: {action}")
        except FollowUpError as exc:
            return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}

    def query_inbox(self, query: Dict[str, Any]) -> Dict[str, Any]:
        return self._service.list_inbox(
            viewer_id=str(query.get("viewer_id", "")),
            role=str(query.get("role", "clinician")),
            status=query.get("status"),
            patient_id=query.get("patient_id"),
            overdue_only=bool(query.get("overdue_only", False)),
        )

    def get_obligation(self, obligation_id: str) -> Dict[str, Any]:
        try:
            return {"ok": True, "obligation": self._service.get_obligation(obligation_id)}
        except NotFoundError as exc:
            return {"ok": False, "error": "NotFoundError", "detail": str(exc)}