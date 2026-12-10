"""Patient companion service — links information requests to follow-up obligations."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.follow_up.clock import Clock, SystemClock
from src.medical.follow_up.errors import (
    ClosureEvidenceError,
    DuplicateResponseError,
    ExpiredRequestError,
    IdempotencyConflictError,
    InvalidActionError,
    NotFoundError,
    StaleRevisionError,
    WithdrawnRequestError,
)
from src.medical.follow_up.models import (
    FollowUpResult,
    ImpactKind,
    ImpactRecord,
    ObligationAction,
    ObligationStatus,
)
from src.medical.follow_up.service import FollowUpInboxService, build_follow_up_service, get_follow_up_inbox_service
from src.medical.patient_companion.follow_up_domain_models import (
    InformationRequest,
    InformationRequestStatus,
    PatientResponse,
    PatientResponseStatus,
    PermittedResponseType,
    SharingConsentGrant,
    SharingScope,
)
from src.medical.patient_companion.follow_up_policy import PatientCompanionPolicy
from src.medical.patient_companion.repository import PatientCompanionRepository
from src.medical.patient_companion.views import clinician_request_bundle, patient_companion_home


class FollowUpInformationExchangeService:
    def __init__(
        self,
        *,
        repository: PatientCompanionRepository,
        follow_up: FollowUpInboxService,
        policy: PatientCompanionPolicy,
        clock: Optional[Clock] = None,
    ) -> None:
        self._repo = repository
        self._follow_up = follow_up
        self._policy = policy
        self._clock = clock or SystemClock()

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    def _idempotency_scope(self, actor_id: str, resource_id: str, command_key: str) -> str:
        return f"{actor_id}:pc:{resource_id}:{command_key}"

    def _run_idempotent(
        self,
        *,
        actor_id: str,
        resource_id: str,
        command_key: str,
        payload: Dict[str, Any],
        handler,
    ) -> Dict[str, Any]:
        scope = self._idempotency_scope(actor_id, resource_id, command_key)
        status, cached = self._repo.check_idempotency(scope, payload)
        if status == "conflict":
            raise IdempotencyConflictError(f"command_key {command_key} reused with different payload")
        if status == "replay" and cached is not None:
            return cached
        result = handler()
        self._repo.store_idempotency(scope, payload, result)
        return result

    def _obligation_open(self, obligation_id: str) -> Dict[str, Any]:
        view = self._follow_up.get_obligation(obligation_id)
        if view["status"] == ObligationStatus.CLOSED.value:
            raise InvalidActionError("obligation is closed")
        return view

    def _is_request_expired(self, request: InformationRequest) -> bool:
        due = datetime.fromisoformat(request.due_at)
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        return self._clock.now() > due

    def create_information_request(
        self,
        *,
        obligation_id: str,
        issuing_actor_id: str,
        purpose: str,
        patient_visible_wording: str,
        permitted_response_type: str,
        due_at: str,
        clinician_notes: str = "",
        command_key: str,
        expected_revision: int,
        locale_wordings: Optional[Dict[str, str]] = None,
        preferred_locale: str = "en",
    ) -> Dict[str, Any]:
        payload = {
            "action": "create_information_request",
            "obligation_id": obligation_id,
            "command_key": command_key,
        }

        def _handler() -> Dict[str, Any]:
            obligation = self._obligation_open(obligation_id)
            if int(obligation["revision"]) != expected_revision:
                raise StaleRevisionError(
                    f"expected revision {expected_revision}, current {obligation['revision']}"
                )
            patient_id = str(obligation["patient_id"])
            try:
                response_type = PermittedResponseType(permitted_response_type)
            except ValueError as exc:
                raise InvalidActionError(f"unknown permitted_response_type: {permitted_response_type}") from exc
            now = self._now_iso()
            wordings = dict(locale_wordings or {})
            if not wordings:
                wordings = {"en": patient_visible_wording}
            preferred = (preferred_locale or "en").strip().lower()
            visible = wordings.get(preferred) or patient_visible_wording
            request = InformationRequest(
                request_id=str(uuid4()),
                obligation_id=obligation_id,
                patient_id=patient_id,
                purpose=purpose,
                permitted_response_type=response_type,
                issuing_actor_id=issuing_actor_id,
                due_at=due_at,
                version=1,
                patient_visible_wording=visible,
                status=InformationRequestStatus.ACTIVE,
                created_at=now,
                updated_at=now,
                clinician_notes=clinician_notes,
                preferred_locale=preferred,
                locale_wordings=wordings,
            )
            self._repo.save_request(request)
            updated_ob = self._follow_up.record_companion_event(
                obligation_id=obligation_id,
                actor_id=issuing_actor_id,
                action=ObligationAction.INFORMATION_REQUEST_ISSUED,
                detail={"request_id": request.request_id, "purpose": purpose},
                expected_revision=expected_revision,
            )
            return {"request": request.to_dict(), "obligation": updated_ob}

        return self._run_idempotent(
            actor_id=issuing_actor_id,
            resource_id=obligation_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def withdraw_information_request(
        self,
        *,
        request_id: str,
        actor_id: str,
        command_key: str,
        expected_revision: int,
    ) -> Dict[str, Any]:
        payload = {"action": "withdraw_information_request", "request_id": request_id}

        def _handler() -> Dict[str, Any]:
            request = self._repo.get_request(request_id)
            if request is None:
                raise NotFoundError(f"request not found: {request_id}")
            if request.status != InformationRequestStatus.ACTIVE:
                raise InvalidActionError("request not active")
            request.status = InformationRequestStatus.WITHDRAWN
            request.updated_at = self._now_iso()
            self._repo.save_request(request)
            updated_ob = self._follow_up.record_companion_event(
                obligation_id=request.obligation_id,
                actor_id=actor_id,
                action=ObligationAction.INFORMATION_REQUEST_WITHDRAWN,
                detail={"request_id": request_id},
                expected_revision=expected_revision,
            )
            return {"request": request.to_dict(), "obligation": updated_ob}

        return self._run_idempotent(
            actor_id=actor_id,
            resource_id=request_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def _active_grant(self, patient_id: str, scope: SharingScope) -> Optional[SharingConsentGrant]:
        for grant in self._repo.list_grants(patient_id):
            if grant.scope == scope and grant.revoked_at is None:
                return grant
        return None

    def grant_sharing_consent(
        self,
        *,
        patient_id: str,
        patient_actor_id: str,
        scope: str,
        command_key: str,
    ) -> Dict[str, Any]:
        sharing_scope = SharingScope(scope)
        purpose = self._policy.purpose_for_scope(sharing_scope)
        existing = self._active_grant(patient_id, sharing_scope)
        version = 1 if existing is None else existing.grant_version + 1
        if existing:
            existing.revoked_at = self._now_iso()
            self._repo.save_grant(existing)
        grant = SharingConsentGrant(
            grant_id=str(uuid4()),
            patient_id=patient_id,
            scope=sharing_scope,
            purpose=purpose,
            grant_version=version,
            effective_at=self._now_iso(),
        )
        self._repo.save_grant(grant)
        return {"grant": grant.to_dict(), "command_key": command_key, "patient_actor_id": patient_actor_id}

    def revoke_sharing_consent(
        self,
        *,
        patient_id: str,
        scope: str,
        patient_actor_id: str,
    ) -> Dict[str, Any]:
        sharing_scope = SharingScope(scope)
        active = self._active_grant(patient_id, sharing_scope)
        if active is None:
            raise NotFoundError("no active grant for scope")
        active.revoked_at = self._now_iso()
        self._repo.save_grant(active)
        return {"revoked": active.to_dict(), "patient_actor_id": patient_actor_id}

    def submit_patient_response(
        self,
        *,
        request_id: str,
        patient_actor_id: str,
        patient_id: str,
        body: str,
        command_key: str,
        correction_of_response_id: Optional[str] = None,
        language: str = "en",
    ) -> Dict[str, Any]:
        payload = {
            "action": "submit_patient_response",
            "request_id": request_id,
            "body": body,
            "correction_of_response_id": correction_of_response_id,
            "language": language,
        }

        def _handler() -> Dict[str, Any]:
            request = self._repo.get_request(request_id)
            if request is None:
                raise NotFoundError(f"request not found: {request_id}")
            if request.patient_id != patient_id:
                raise InvalidActionError("patient_id does not match information request")
            if request.status == InformationRequestStatus.WITHDRAWN:
                raise WithdrawnRequestError("information request withdrawn by clinician")
            expired = self._is_request_expired(request)
            if expired:
                request.status = InformationRequestStatus.EXPIRED
                request.updated_at = self._now_iso()
                self._repo.save_request(request)
                if not self._policy.allow_late_submission:
                    raise ExpiredRequestError("information request past due time")
            if request.status == InformationRequestStatus.EXPIRED and not self._policy.allow_late_submission:
                raise ExpiredRequestError("information request expired")
            if request.permitted_response_type == PermittedResponseType.DEVICE_DIARY:
                if self._policy.device_diary_requires_consent:
                    if self._active_grant(patient_id, SharingScope.DEVICE) is None and self._active_grant(
                        patient_id, SharingScope.DIARY
                    ) is None:
                        raise InvalidActionError("device or diary sharing consent required")
            prior = self._repo.list_responses_for_request(request_id)
            active = [
                r
                for r in prior
                if r.status not in (PatientResponseStatus.SUPERSEDED, PatientResponseStatus.REJECTED_EXPIRED)
            ]
            next_rev = 1
            if correction_of_response_id:
                if not self._policy.allow_correction_after_review:
                    raise InvalidActionError("corrections after review disabled by policy")
                target = self._repo.get_response(correction_of_response_id)
                if target is None or target.request_id != request_id:
                    raise NotFoundError("correction target not found")
                if target.status != PatientResponseStatus.RECORDED:
                    raise InvalidActionError("can only correct recorded responses")
                ob_snapshot = self._follow_up.get_obligation(request.obligation_id)
                if ob_snapshot["status"] == ObligationStatus.CLOSED.value:
                    impact = ImpactRecord(
                        impact_id=str(uuid4()),
                        finding_id=str(ob_snapshot["finding_id"]),
                        patient_id=patient_id,
                        kind=ImpactKind.CLOSURE_RESULT_CORRECTED,
                        finding_revision=1,
                        summary="Patient companion correction requires obligation reconsideration",
                        corrected_result_id=target.result_id,
                        corrected_result_version=target.result_version,
                    )
                    self._follow_up.record_impact(impact)
                target.status = PatientResponseStatus.SUPERSEDED
                self._repo.save_response(target)
                next_rev = target.response_revision + 1
            elif active:
                if any(r.status in (PatientResponseStatus.SUBMITTED, PatientResponseStatus.UNDER_REVIEW) for r in active):
                    raise DuplicateResponseError("response already pending review")
                if any(r.status == PatientResponseStatus.RECORDED for r in active):
                    raise DuplicateResponseError("use correction_of_response_id for material correction")
                next_rev = max(r.response_revision for r in active) + 1

            response = PatientResponse(
                response_id=str(uuid4()),
                request_id=request_id,
                obligation_id=request.obligation_id,
                patient_id=patient_id,
                request_version=request.version,
                response_revision=next_rev,
                body=body,
                patient_actor_id=patient_actor_id,
                status=PatientResponseStatus.SUBMITTED,
                submitted_at=self._now_iso(),
                language=(language or "en").strip().lower()[:8] or "en",
                supersedes_response_id=correction_of_response_id,
            )
            self._repo.save_response(response)
            obligation_view = self._follow_up.get_obligation(request.obligation_id)
            updated_ob = self._follow_up.record_companion_event(
                obligation_id=request.obligation_id,
                actor_id=patient_actor_id,
                action=ObligationAction.PATIENT_RESPONSE_RECEIVED,
                detail={
                    "request_id": request_id,
                    "response_id": response.response_id,
                    "response_revision": response.response_revision,
                },
                expected_revision=int(obligation_view["revision"]),
            )
            if updated_ob["status"] == ObligationStatus.CLOSED.value:
                raise InvalidActionError("patient response must not close obligation")
            return {"response": response.to_dict(), "obligation": updated_ob}

        return self._run_idempotent(
            actor_id=patient_actor_id,
            resource_id=request_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def clinician_review_response(
        self,
        *,
        response_id: str,
        clinician_actor_id: str,
        review_id: str,
        command_key: str,
        expected_obligation_revision: int,
        internal_notes: str = "",
    ) -> Dict[str, Any]:
        payload = {"action": "clinician_review_response", "response_id": response_id, "review_id": review_id}

        def _handler() -> Dict[str, Any]:
            response = self._repo.get_response(response_id)
            if response is None:
                raise NotFoundError(f"response not found: {response_id}")
            request = self._repo.get_request(response.request_id)
            if request is None:
                raise NotFoundError("parent request missing")
            if response.status not in (PatientResponseStatus.SUBMITTED, PatientResponseStatus.UNDER_REVIEW):
                raise InvalidActionError("response not awaiting review")
            obligation = self._follow_up.get_obligation(response.obligation_id)
            finding_id = str(obligation["finding_id"])
            result_id = response.result_id or f"pc-result-{response.response_id}"
            result_version = response.result_version or response.response_revision
            summary = response.body if not internal_notes else f"{response.body} | clinician: {internal_notes}"
            result = FollowUpResult(
                result_id=result_id,
                patient_id=response.patient_id,
                finding_id=finding_id,
                result_version=result_version,
                kind=self._policy.map_result_kind,
                summary=summary,
            )
            self._follow_up.register_result(result)
            self._follow_up.record_result_arrival(
                obligation_id=response.obligation_id,
                actor_id=clinician_actor_id,
                result_id=result_id,
                result_version=result_version,
                expected_revision=expected_obligation_revision,
                command_key=f"{command_key}-arrive",
            )
            ob_after_arrive = self._follow_up.get_obligation(response.obligation_id)
            self._follow_up.record_result_review(
                obligation_id=response.obligation_id,
                actor_id=clinician_actor_id,
                result_id=result_id,
                result_version=result_version,
                review_id=review_id,
                expected_revision=int(ob_after_arrive["revision"]),
                command_key=f"{command_key}-review",
            )
            response.status = PatientResponseStatus.RECORDED
            response.result_id = result_id
            response.result_version = result_version
            response.review_id = review_id
            self._repo.save_response(response)
            ob_view = self._follow_up.get_obligation(response.obligation_id)
            updated_ob = self._follow_up.record_companion_event(
                obligation_id=response.obligation_id,
                actor_id=clinician_actor_id,
                action=ObligationAction.PATIENT_RESPONSE_REVIEWED,
                detail={
                    "response_id": response_id,
                    "review_id": review_id,
                    "result_id": result_id,
                    "result_version": result_version,
                },
                expected_revision=int(ob_view["revision"]),
            )
            return {
                "response": response.to_dict(),
                "result": result.to_dict(),
                "obligation": updated_ob,
                "obligation_still_open": updated_ob["status"] != ObligationStatus.CLOSED.value,
            }

        return self._run_idempotent(
            actor_id=clinician_actor_id,
            resource_id=response_id,
            command_key=command_key,
            payload=payload,
            handler=_handler,
        )

    def close_obligation_with_reviewed_response(
        self,
        *,
        response_id: str,
        clinician_actor_id: str,
        command_key: str,
        expected_obligation_revision: int,
    ) -> Dict[str, Any]:
        response = self._repo.get_response(response_id)
        if response is None:
            raise NotFoundError(f"response not found: {response_id}")
        if response.status != PatientResponseStatus.RECORDED or not response.review_id:
            raise ClosureEvidenceError("response must be recorded with review before closure")
        closed = self._follow_up.close_obligation(
            obligation_id=response.obligation_id,
            actor_id=clinician_actor_id,
            result_id=str(response.result_id),
            result_version=int(response.result_version or 1),
            review_id=str(response.review_id),
            expected_revision=expected_obligation_revision,
            command_key=command_key,
        )
        return {"obligation": closed, "response_id": response_id}

    def apply_material_correction_reopen(
        self,
        *,
        superseded_response_id: str,
        corrected_response_id: str,
        impact_id: str,
    ) -> Dict[str, Any]:
        """After a corrected patient response is recorded, invalidate prior closure via follow-up impact."""
        old = self._repo.get_response(superseded_response_id)
        new = self._repo.get_response(corrected_response_id)
        if old is None or new is None:
            raise NotFoundError("response missing for correction reopen")
        snap: Dict[str, Any] = {}
        if old.review_id and old.result_id:
            snap = {
                "review_id": old.review_id,
                "result_id": old.result_id,
                "result_version": old.result_version,
                "response_id": old.response_id,
            }
            new.prior_review_snapshots.append(snap)
            self._repo.save_response(new)
        obligation = self._follow_up.get_obligation(new.obligation_id)
        impact = ImpactRecord(
            impact_id=impact_id,
            finding_id=str(obligation["finding_id"]),
            patient_id=new.patient_id,
            kind=ImpactKind.CLOSURE_RESULT_CORRECTED,
            finding_revision=1,
            summary="Patient companion material correction after clinician review",
            corrected_result_id=old.result_id,
            corrected_result_version=old.result_version,
        )
        result = self._follow_up.record_impact(impact)
        ob = self._follow_up.get_obligation(new.obligation_id)
        reconsideration = ob.get("reopen_kind") == "closure_invalidated"
        return {
            "impact": result,
            "obligation": ob,
            "reconsideration_required": reconsideration,
            "prior_review": snap,
        }

    def patient_home(self, patient_id: str) -> Dict[str, Any]:
        requests = self._repo.list_requests_for_patient(patient_id)
        by_req: Dict[str, List[PatientResponse]] = {}
        for req in requests:
            by_req[req.request_id] = self._repo.list_responses_for_request(req.request_id)
        grants = self._repo.list_grants(patient_id)
        return patient_companion_home(
            patient_id=patient_id,
            requests=requests,
            responses_by_request=by_req,
            grants=grants,
        )

    def clinician_bundle_for_obligation(self, obligation_id: str) -> Dict[str, Any]:
        requests = self._repo.list_requests_for_obligation(obligation_id)
        obligation = self._follow_up.get_obligation(obligation_id)
        reconsider = bool(obligation.get("prior_closure_snapshots"))
        bundles = []
        for req in requests:
            responses = self._repo.list_responses_for_request(req.request_id)
            bundles.append(
                clinician_request_bundle(req, responses, reconsideration_required=reconsider)
            )
        return {"obligation_id": obligation_id, "requests": bundles, "obligation": obligation}


def build_follow_up_exchange_service(
    *,
    db_path: str = ":memory:",
    follow_up: Optional[FollowUpInboxService] = None,
    policy: Optional[PatientCompanionPolicy] = None,
    clock: Optional[Clock] = None,
) -> FollowUpInformationExchangeService:
    return FollowUpInformationExchangeService(
        repository=PatientCompanionRepository(db_path=db_path),
        follow_up=follow_up or build_follow_up_service(db_path=db_path, clock=clock),
        policy=policy or PatientCompanionPolicy.load(),
        clock=clock,
    )


def _companion_db_path() -> str:
    import os
    from pathlib import Path

    override = (os.environ.get("S3M_MEDX_FOLLOW_UP_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/follow_up_inbox.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


@lru_cache(maxsize=1)
def get_follow_up_exchange_service() -> FollowUpInformationExchangeService:
    db_path = _companion_db_path()
    return build_follow_up_exchange_service(
        db_path=db_path,
        follow_up=get_follow_up_inbox_service(),
    )