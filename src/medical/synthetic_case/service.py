"""Orchestrates the authoritative demo06 synthetic case across MEDX stores."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.case.events import MedxEventType
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.service import get_medx_case_store
from src.medical.fhir.intake import import_fhir_bundle_envelope, load_fixture_envelope
from src.medical.fhir.store import get_intake_store
from src.medical.follow_up.models import FollowUpResult
from src.medical.follow_up.service import get_follow_up_inbox_service
from src.medical.persistence.store import clear_medx_store_singleton, get_medx_store
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import get_patient_evidence_service, get_profile_store
from src.medical.synthetic_case.constants import (
    DEMO06_CASE_ID,
    DEMO06_CHECKPOINT_LABEL,
    DEMO06_FOLLOWUP_RESULT_ID,
    DEMO06_FOLLOWUP_REVIEW_ID,
    DEMO06_IMPACT_ID,
    DEMO06_PATIENT_ID,
    DEMO06_TENANT_ID,
    FIXTURE_AMENDED,
    FIXTURE_ORIGINAL,
    HANDOFF_CONSUMERS,
    WORKFLOW_FINDING_ID,
)
from src.medical.synthetic_case.consumers import (
    CONSUMER_DISPATCH,
    build_consumer_payload,
    consume_change_brief_compat,
    consume_follow_up_obligation,
    consume_pet_source_revision,
)
from src.medical.synthetic_case.handoff_store import SyntheticCaseHandoffStore
from src.medical.workflow.change_brief_service import MedxChangeBriefService
from src.medical.workflow.findings_service import get_findings_workflow_service
from src.medical.workflow.repository import WorkflowRepository

_FAIL_AFTER_ENV = "S3M_MEDX_HANDOFF_FAIL_AFTER"


class SyntheticCaseService:
    """Single entry point for demo06 import, handoff, clinician workflow, and verification."""

    def __init__(self) -> None:
        self._profile = get_profile_store()
        self._handoff = SyntheticCaseHandoffStore(self._profile)
        self._intake = get_intake_store()
        self._last_original_context: Dict[str, Any] = {}

    def demo_principal(self, *, actor_id: str = "care-team-radiologist") -> MedxPrincipal:
        return MedxPrincipal(
            tenant_id=DEMO06_TENANT_ID,
            actor_id=actor_id,
            allowed_patient_ids=frozenset({DEMO06_PATIENT_ID, "*"}),
        )

    def reset_case(self) -> Dict[str, Any]:
        """Reset durable demo stores while preserving migration seed rows in profile DB."""
        from src.medical.case.service import clear_medx_case_service_caches
        from src.medical.fhir.store import clear_intake_store_singleton
        from src.medical.pet.service import get_profile_store

        clear_medx_store_singleton()
        clear_intake_store_singleton()
        get_profile_store.cache_clear()  # type: ignore[attr-defined]
        get_patient_evidence_service.cache_clear()  # type: ignore[attr-defined]
        get_findings_workflow_service.cache_clear()  # type: ignore[attr-defined]
        get_follow_up_inbox_service.cache_clear()  # type: ignore[attr-defined]
        clear_medx_case_service_caches()

        db_dir = Path(os.environ.get("S3M_MEDX_SYNTHETIC_DB_DIR", "data/medical/synthetic_case"))
        db_dir.mkdir(parents=True, exist_ok=True)
        for path in list(db_dir.glob("*.db")) + list(db_dir.glob("*.sqlite3")):
            path.unlink(missing_ok=True)
        for env_key in (
            "S3M_MEDX_PROFILE_DB",
            "S3M_MEDX_FHIR_INTAKE_DB",
            "S3M_MEDX_FOLLOW_UP_DB",
            "S3M_MEDX_CASE_DB",
            "MEDX_DB_PATH",
            "MEDX_WORKFLOW_DB_PATH",
        ):
            override = (os.environ.get(env_key) or "").strip()
            if override:
                Path(override).unlink(missing_ok=True)

        self._profile = get_profile_store()
        self._handoff = SyntheticCaseHandoffStore(self._profile)
        self._intake = get_intake_store()

        case_store = get_medx_case_store()
        case_store._conn.execute('DELETE FROM medx_checkpoint WHERE case_id=?;', (DEMO06_CASE_ID,))
        case_store._conn.execute('DELETE FROM medx_event WHERE case_id=?;', (DEMO06_CASE_ID,))
        case_store.commit_unit_of_work(
            DEMO06_CASE_ID,
            [(MedxEventType.CASE_OPENED, {"case_id": DEMO06_CASE_ID, "owner": "care-team-radiologist", "task_status": "open"}, None)],
        )
        self._last_original_context = {}
        return {"reset": True, "case_id": DEMO06_CASE_ID}

    def import_envelope(
        self, envelope: Dict[str, Any], *, process_handoff: bool = True
    ) -> Dict[str, Any]:
        """Authoritative FHIR intake commit, then durable handoff enqueue."""
        result = import_fhir_bundle_envelope(envelope, store=self._intake)
        body = result.to_dict()
        if result.status != "committed":
            return {"import": body, "handoff_enqueued": False}
        if body.get("idempotent_replay"):
            return {
                "import": body,
                "handoff_enqueued": 0,
                "handoff_processed": {"completed": 0, "failed": 0, "pending": 0},
            }

        prior_context = self._last_original_context if envelope.get("predecessor") else None
        payload = build_consumer_payload(
            envelope=envelope,
            intake_key=result.intake_key,
            import_result=body,
            prior_context=prior_context,
        )
        if not envelope.get("predecessor"):
            self._last_original_context = {
                "envelope": envelope,
                "intake_key": result.intake_key,
            }

        jobs: List[str] = []
        for consumer in HANDOFF_CONSUMERS:
            idem = f"{result.intake_key}:{consumer}"
            jobs.append(
                self._handoff.enqueue(
                    case_id=DEMO06_CASE_ID,
                    intake_key=result.intake_key,
                    consumer=consumer,
                    idempotency_key=idem,
                    payload=payload,
                )
            )
        processed: Dict[str, Any] = {"completed": 0, "failed": 0, "pending": len(jobs)}
        if process_handoff:
            processed = self.process_pending_handoffs()
        return {
            "import": body,
            "handoff_enqueued": len(jobs),
            "handoff_processed": processed,
        }

    def import_original_fixture(self) -> Dict[str, Any]:
        env = load_fixture_envelope(str(FIXTURE_ORIGINAL))
        return self.import_envelope(env)

    def import_amended_fixture(self) -> Dict[str, Any]:
        env = load_fixture_envelope(str(FIXTURE_AMENDED))
        if self._last_original_context:
            payload_ctx = dict(self._last_original_context)
            payload_ctx["workflow_finding_revision_id"] = self._handoff.resolve_identifier(
                case_id=DEMO06_CASE_ID,
                logical_role="workflow_finding_revision",
                store_name=f"intake:{self._last_original_context['intake_key']}",
            )
            payload_ctx["change_brief_revision_id"] = self._handoff.resolve_identifier(
                case_id=DEMO06_CASE_ID,
                logical_role="change_brief_revision",
                store_name=f"intake:{self._last_original_context['intake_key']}",
            )
            self._last_original_context = payload_ctx
        return self.import_envelope(env)

    def process_pending_handoffs(self, *, stop_after: Optional[str] = None) -> Dict[str, Any]:
        principal = self.demo_principal()
        evidence = get_patient_evidence_service()
        workflow_repo = WorkflowRepository(self._profile)
        follow_up = get_follow_up_inbox_service()
        persistence = get_medx_store()
        case_store = get_medx_case_store()
        change_brief = MedxChangeBriefService()

        completed = 0
        failed = 0
        fail_after = (os.environ.get(_FAIL_AFTER_ENV) or stop_after or "").strip()

        for job in self._handoff.list_pending():
            consumer = job["consumer"]
            if fail_after and consumer == fail_after:
                self._handoff.mark_failed(job["job_id"], "simulated_interrupted_consumer")
                failed += 1
                break
            handler = CONSUMER_DISPATCH.get(consumer)
            if handler is None:
                self._handoff.mark_failed(job["job_id"], f"unknown_consumer:{consumer}")
                failed += 1
                continue
            try:
                if consumer == "pet_source_revision":
                    handler(
                        payload=job["payload"],
                        evidence=evidence,
                        handoff=self._handoff,
                        principal=principal,
                    )
                elif consumer == "workflow_finding":
                    out = handler(
                        payload=job["payload"],
                        evidence=evidence,
                        workflow_repo=workflow_repo,
                        handoff=self._handoff,
                        principal=principal,
                    )
                    if not self._last_original_context.get("workflow_finding_revision_id"):
                        self._last_original_context["workflow_finding_revision_id"] = out.get("revision_id")
                elif consumer == "follow_up_obligation":
                    handler(payload=job["payload"], follow_up=follow_up, handoff=self._handoff)
                elif consumer == "case_ledger":
                    handler(payload=job["payload"], case_store=case_store, handoff=self._handoff)
                elif consumer == "persistence_delivery":
                    handler(payload=job["payload"], persistence=persistence)
                elif consumer == "change_brief_compat":
                    out = handler(
                        payload=job["payload"],
                        change_brief=change_brief,
                        handoff=self._handoff,
                    )
                    if out.get("revision_id"):
                        self._last_original_context["change_brief_revision_id"] = out["revision_id"]
                self._handoff.mark_completed(job["job_id"])
                completed += 1
            except Exception as exc:
                self._handoff.mark_failed(job["job_id"], str(exc))
                failed += 1
                break
        return {
            "completed": completed,
            "failed": failed,
            "pending": self._handoff.pending_count(),
        }

    def get_cited_finding(self, *, actor_id: str = "care-team-radiologist") -> Dict[str, Any]:
        principal = self.demo_principal(actor_id=actor_id)
        return get_findings_workflow_service().get_finding_detail(
            principal, finding_id=WORKFLOW_FINDING_ID
        )

    def record_clinician_review(
        self,
        *,
        expected_revision_id: str,
        actor_id: str = "care-team-radiologist",
    ) -> Dict[str, Any]:
        principal = self.demo_principal(actor_id=actor_id)
        detail = get_findings_workflow_service().get_finding_detail(
            principal, finding_id=WORKFLOW_FINDING_ID
        )
        evidence_viewed = [e["evidence_revision_id"] for e in detail["edges"]]
        review = get_findings_workflow_service().submit_review(
            principal,
            finding_id=WORKFLOW_FINDING_ID,
            expected_revision_id=expected_revision_id,
            decision="accepted",
            reason="Synthetic clinician attestation for demo06 original report.",
            evidence_viewed=evidence_viewed,
        )
        case_store = get_medx_case_store()
        case_store.commit_unit_of_work(
            DEMO06_CASE_ID,
            [
                (
                    MedxEventType.CLINICIAN_REVIEW,
                    {
                        "review_id": str(review.get("review_id") or review.get("id") or "review-demo06"),
                        "verdict": "accepted",
                        "completed_at": review.get("reviewed_at"),
                    },
                    review.get("reviewed_at"),
                )
            ],
        )
        return review

    def close_follow_up_with_evidence(self, *, actor_id: str = "care-team-radiologist") -> Dict[str, Any]:
        follow_up = get_follow_up_inbox_service()
        ob_id = self._handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="follow_up_obligation",
            store_name="follow_up_inbox",
        )
        if not ob_id:
            raise RuntimeError("follow_up obligation not projected")
        obligation = follow_up._repo.get_obligation(ob_id)
        if obligation is None:
            raise RuntimeError("obligation missing")

        result = FollowUpResult(
            result_id=DEMO06_FOLLOWUP_RESULT_ID,
            patient_id=DEMO06_PATIENT_ID,
            finding_id=WORKFLOW_FINDING_ID,
            result_version=1,
            kind="imaging",
            summary="Synthetic CT chest stability documented for demo closure.",
            withdrawn=False,
        )
        follow_up.register_result(result)
        follow_up.record_result_review(
            obligation_id=ob_id,
            actor_id=actor_id,
            result_id=DEMO06_FOLLOWUP_RESULT_ID,
            result_version=1,
            review_id=DEMO06_FOLLOWUP_REVIEW_ID,
            expected_revision=obligation.revision,
            command_key="demo06-close-review",
        )
        closed = follow_up.close_obligation(
            obligation_id=ob_id,
            actor_id=actor_id,
            result_id=DEMO06_FOLLOWUP_RESULT_ID,
            result_version=1,
            review_id=DEMO06_FOLLOWUP_REVIEW_ID,
            expected_revision=obligation.revision + 1,
            command_key="demo06-close",
        )
        case_store = get_medx_case_store()
        case_store.commit_unit_of_work(
            DEMO06_CASE_ID,
            [
                (
                    MedxEventType.TASK_TRANSITION,
                    {"status": "closed", "obligation_id": ob_id},
                    None,
                )
            ],
        )
        return {"obligation": closed}

    def record_pre_amendment_checkpoint(self) -> Dict[str, Any]:
        case_store = get_medx_case_store()
        events = case_store.fetch_events_as_of_current(DEMO06_CASE_ID)
        txn_serial = events[-1].txn_serial if events else 0
        cp = case_store.ensure_checkpoint(
            DEMO06_CASE_ID, txn_serial, label=DEMO06_CHECKPOINT_LABEL
        )
        return {"checkpoint_id": cp.checkpoint_id, "txn_serial": txn_serial, "label": DEMO06_CHECKPOINT_LABEL}

    def unified_state(self) -> Dict[str, Any]:
        follow_up = get_follow_up_inbox_service()
        ob_id = self._handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="follow_up_obligation",
            store_name="follow_up_inbox",
        )
        obligation = follow_up._repo.get_obligation(ob_id).to_dict() if ob_id else None
        intake_snap = self._intake.list_workflow_snapshot(DEMO06_PATIENT_ID)
        impact_row = follow_up._repo.get_impact(DEMO06_IMPACT_ID)
        effective_impacts = 1 if impact_row is not None else 0
        return {
            "case_id": DEMO06_CASE_ID,
            "patient_id": DEMO06_PATIENT_ID,
            "workflow_finding_id": WORKFLOW_FINDING_ID,
            "fhir_intake_snapshot": intake_snap,
            "follow_up_obligation": obligation,
            "handoff_pending": self._handoff.pending_count(),
            "effective_impact_keys": effective_impacts,
        }

    def migration_verify_legacy_reviews(self) -> Dict[str, Any]:
        """Confirm seeded identifier map preserves access to legacy synthetic finding id."""
        legacy = self._handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="finding_legacy_seed",
            store_name="workflow_findings",
        )
        mapped = self._handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="finding_legacy_seed",
            store_name="workflow_findings_mapped",
        )
        return {
            "legacy_finding_id": legacy,
            "mapped_finding_id": mapped,
            "reviews_accessible": legacy is not None and mapped is not None,
        }

    def historical_snapshot_at_checkpoint(self, checkpoint_id: str) -> Dict[str, Any]:
        from src.medical.case.authz import MedxViewerGrants

        replay = MedxCaseReplayService(get_medx_case_store())
        return replay.snapshot_at_checkpoint(checkpoint_id, MedxViewerGrants.from_role("clinician"))


@lru_cache(maxsize=1)
def get_synthetic_case_service() -> SyntheticCaseService:
    return SyntheticCaseService()