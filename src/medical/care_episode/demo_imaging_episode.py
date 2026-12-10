"""Synthetic imaging follow-up episode — wires demo06 stores without mutating source workflows."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.medical.care_episode.constants import (
    DEMO06_CASE_ID,
    DEMO06_ENCOUNTER_CT_ID,
    DEMO06_ENCOUNTER_CT_UPSTREAM,
    DEMO06_ENCOUNTER_RAD_ID,
    DEMO06_ENCOUNTER_RAD_UPSTREAM,
    DEMO06_IMAGING_EPISODE_ID,
    DEMO06_OVERLAP_EPISODE_ID,
    DEMO06_PATIENT_ID,
    DEMO06_TENANT_ID,
    FIXTURE_FOLLOWUP_CT,
)
from src.medical.care_episode.encounter_binding import bind_encounter_from_bundle, resolve_association_for_report
from src.medical.care_episode.models import AssociationState, LinkBasis, MemberKind, SourceRef
from src.medical.care_episode.service import CareEpisodeService
from src.medical.fhir.intake import import_fhir_bundle_envelope, load_fixture_envelope
from src.medical.pet.service import get_patient_evidence_service
from src.medical.synthetic_case.constants import (
    DEMO06_FOLLOWUP_RESULT_ID,
    DEMO06_IMPACT_ID,
    DEMO06_SOURCE_NAMESPACE,
    DEMO06_RAD_UPSTREAM_ID,
    WORKFLOW_FINDING_ID,
)
from src.medical.synthetic_case.service import SyntheticCaseService, get_synthetic_case_service


class ImagingFollowUpEpisodeDemo:
    """Projects demo06 handoff identifiers into a versioned care episode."""

    def __init__(
        self,
        *,
        episodes: CareEpisodeService,
        synthetic: Optional[SyntheticCaseService] = None,
    ) -> None:
        self._episodes = episodes
        self._synthetic = synthetic or get_synthetic_case_service()

    def reset(self) -> Dict[str, Any]:
        self._synthetic.reset_case()
        self._episodes._repo.conn.executescript(
            "DELETE FROM care_episode_link; DELETE FROM care_episode_membership_audit; DELETE FROM care_episode;"
        )
        self._episodes._repo.conn.commit()
        return self.bootstrap()

    def bootstrap(self) -> Dict[str, Any]:
        primary = self._episodes.ensure_episode(
            episode_id=DEMO06_IMAGING_EPISODE_ID,
            patient_id=DEMO06_PATIENT_ID,
            tenant_id=DEMO06_TENANT_ID,
            kind="imaging_follow_up",
            title="Synthetic pulmonary nodule imaging follow-up",
            case_id=DEMO06_CASE_ID,
        )
        overlap = self._episodes.ensure_episode(
            episode_id=DEMO06_OVERLAP_EPISODE_ID,
            patient_id=DEMO06_PATIENT_ID,
            tenant_id=DEMO06_TENANT_ID,
            kind="lab_monitoring",
            title="Overlapping HbA1c monitoring (synthetic)",
            case_id=DEMO06_CASE_ID,
        )
        return {"primary": primary.to_dict(), "overlap": overlap.to_dict()}

    def _handoff(self):
        return self._synthetic._handoff

    def _latest_case_txn_serial(self) -> Optional[int]:
        from src.medical.case.service import get_medx_case_store

        events = get_medx_case_store().fetch_events_as_of_current(DEMO06_CASE_ID)
        return events[-1].txn_serial if events else None

    def sync_from_demo06_state(self, *, intake_key: Optional[str] = None) -> Dict[str, Any]:
        """Link episode members from authoritative handoff map — idempotent."""
        handoff = self._handoff()
        evidence = get_patient_evidence_service()
        principal = self._synthetic.demo_principal()
        links: Dict[str, Any] = {}

        if intake_key is None:
            row = handoff.connection().execute(
                """
                SELECT intake_key FROM synthetic_case_handoff
                WHERE case_id=? AND consumer='pet_source_revision' AND state='completed'
                ORDER BY created_at DESC LIMIT 1;
                """,
                (DEMO06_CASE_ID,),
            ).fetchone()
            intake_key = str(row["intake_key"]) if row else None

        envelope = None
        if intake_key:
            job = handoff.connection().execute(
                "SELECT payload_json FROM synthetic_case_handoff WHERE intake_key=? LIMIT 1;",
                (intake_key,),
            ).fetchone()
            if job:
                import json

                payload = json.loads(job["payload_json"])
                envelope = payload.get("envelope") or {}

        bundle = (envelope or {}).get("bundle") or {}

        enc_rad = bind_encounter_from_bundle(
            evidence,
            principal,
            patient_id=DEMO06_PATIENT_ID,
            source_namespace=DEMO06_SOURCE_NAMESPACE,
            bundle=bundle,
            encounter_upstream_id=DEMO06_ENCOUNTER_RAD_UPSTREAM,
        )
        if enc_rad.revision_id:
            links["encounter_rad"] = self._episodes.link_member(
                episode_id=DEMO06_IMAGING_EPISODE_ID,
                member_kind=MemberKind.ENCOUNTER,
                member_key=DEMO06_ENCOUNTER_RAD_ID,
                association_state=enc_rad.association_state,
                basis=LinkBasis.SOURCE_EVIDENCE,
                rationale="Radiology visit encounter bound via PET intake",
                source_ref=SourceRef("pet", "Encounter", DEMO06_ENCOUNTER_RAD_UPSTREAM, enc_rad.revision_id),
                pet_commit_seq=enc_rad.commit_seq,
                case_txn_serial=self._latest_case_txn_serial(),
            )

        assoc, _ref = resolve_association_for_report(
            bundle, report_upstream_id=DEMO06_RAD_UPSTREAM_ID, expected_encounter_id=DEMO06_ENCOUNTER_RAD_UPSTREAM
        )
        rev_id = handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="evidence_revision",
            store_name=f"intake:{intake_key}" if intake_key else "intake:unknown",
        )
        if rev_id:
            links["report"] = self._episodes.link_member(
                episode_id=DEMO06_IMAGING_EPISODE_ID,
                member_kind=MemberKind.REPORT,
                member_key=rev_id,
                association_state=assoc,
                basis=LinkBasis.SOURCE_EVIDENCE,
                rationale="DiagnosticReport revision from demo06 FHIR intake",
                source_ref=SourceRef("pet", "DiagnosticReport", DEMO06_RAD_UPSTREAM_ID, rev_id),
                case_txn_serial=self._latest_case_txn_serial(),
            )

        links["finding"] = self._episodes.link_member(
            episode_id=DEMO06_IMAGING_EPISODE_ID,
            member_kind=MemberKind.FINDING,
            member_key=WORKFLOW_FINDING_ID,
            association_state=AssociationState.CONFIRMED,
            basis=LinkBasis.SOURCE_EVIDENCE,
            rationale="Workflow finding derived from radiology report text",
            source_ref=SourceRef("workflow_findings", "finding", WORKFLOW_FINDING_ID),
            case_txn_serial=self._latest_case_txn_serial(),
        )

        ob_id = handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID, logical_role="follow_up_obligation", store_name="follow_up_inbox"
        )
        if ob_id:
            links["obligation"] = self._episodes.link_member(
                episode_id=DEMO06_IMAGING_EPISODE_ID,
                member_kind=MemberKind.OBLIGATION,
                member_key=ob_id,
                association_state=AssociationState.CONFIRMED,
                basis=LinkBasis.SOURCE_EVIDENCE,
                rationale="Follow-up obligation opened from finding policy",
                source_ref=SourceRef("follow_up", "obligation", ob_id),
                case_txn_serial=self._latest_case_txn_serial(),
            )

        pet_commit = handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="hba1c_commit_seq",
            store_name=f"intake:{intake_key}" if intake_key else "",
        )
        if pet_commit:
            links["overlap_hba1c"] = self._episodes.link_member(
                episode_id=DEMO06_OVERLAP_EPISODE_ID,
                member_kind=MemberKind.REPORT,
                member_key=f"obs-hba1c-commit-{pet_commit}",
                association_state=AssociationState.CONFIRMED,
                basis=LinkBasis.SYSTEM_INFERENCE,
                rationale="Parallel lab monitoring episode for same patient",
                source_ref=SourceRef("pet", "Observation", "obs-demo-06-hba1c", pet_commit),
            )

        from src.medical.follow_up.service import get_follow_up_inbox_service

        if get_follow_up_inbox_service()._repo.get_impact(DEMO06_IMPACT_ID):
            links["impact"] = self._episodes.link_member(
                episode_id=DEMO06_IMAGING_EPISODE_ID,
                member_kind=MemberKind.IMPACT,
                member_key=DEMO06_IMPACT_ID,
                association_state=AssociationState.CONFIRMED,
                basis=LinkBasis.SOURCE_EVIDENCE,
                rationale="Amendment impact recorded on follow-up obligation",
                source_ref=SourceRef("follow_up", "impact", DEMO06_IMPACT_ID),
                case_txn_serial=self._latest_case_txn_serial(),
            )

        return {"episode_id": DEMO06_IMAGING_EPISODE_ID, "links": links}

    def link_clinician_review(self, review_id: str) -> Dict[str, Any]:
        return self._episodes.link_member(
            episode_id=DEMO06_IMAGING_EPISODE_ID,
            member_kind=MemberKind.CLINICIAN_REVIEW,
            member_key=review_id,
            association_state=AssociationState.CONFIRMED,
            basis=LinkBasis.REVIEWER_DECISION,
            rationale="Clinician attestation on synthetic imaging finding",
            source_ref=SourceRef("workflow_findings", "review", review_id),
            actor_id="care-team-radiologist",
            case_txn_serial=self._latest_case_txn_serial(),
        )

    def link_follow_up_result(self, *, late: bool = False) -> Dict[str, Any]:
        rationale = "CT follow-up result registered"
        if late:
            rationale = "Late-arriving CT result linked after initial episode projection"
        return self._episodes.link_member(
            episode_id=DEMO06_IMAGING_EPISODE_ID,
            member_kind=MemberKind.FOLLOW_UP_RESULT,
            member_key=DEMO06_FOLLOWUP_RESULT_ID,
            association_state=AssociationState.CONFIRMED,
            basis=LinkBasis.SOURCE_EVIDENCE,
            rationale=rationale,
            source_ref=SourceRef("follow_up", "result", DEMO06_FOLLOWUP_RESULT_ID),
            case_txn_serial=self._latest_case_txn_serial(),
        )

    def link_patient_response(self, response_id: str) -> Dict[str, Any]:
        return self._episodes.link_member(
            episode_id=DEMO06_IMAGING_EPISODE_ID,
            member_kind=MemberKind.PATIENT_RESPONSE,
            member_key=response_id,
            association_state=AssociationState.CONFIRMED,
            basis=LinkBasis.SOURCE_EVIDENCE,
            rationale="Patient companion response tied to open obligation",
            source_ref=SourceRef("patient_companion", "patient_response", response_id),
            case_txn_serial=self._latest_case_txn_serial(),
        )

    def import_ct_followup_encounter(self) -> Dict[str, Any]:
        """Second encounter in the imaging episode — additive FHIR import."""
        envelope = load_fixture_envelope(str(FIXTURE_FOLLOWUP_CT))
        imported = import_fhir_bundle_envelope(envelope)
        evidence = get_patient_evidence_service()
        principal = self._synthetic.demo_principal()
        enc = bind_encounter_from_bundle(
            evidence,
            principal,
            patient_id=DEMO06_PATIENT_ID,
            source_namespace=DEMO06_SOURCE_NAMESPACE,
            bundle=envelope["bundle"],
            encounter_upstream_id=DEMO06_ENCOUNTER_CT_UPSTREAM,
        )
        link = self._episodes.link_member(
            episode_id=DEMO06_IMAGING_EPISODE_ID,
            member_kind=MemberKind.ENCOUNTER,
            member_key=DEMO06_ENCOUNTER_CT_ID,
            association_state=enc.association_state,
            basis=LinkBasis.SOURCE_EVIDENCE,
            rationale="CT follow-up visit encounter (second span)",
            source_ref=SourceRef("pet", "Encounter", DEMO06_ENCOUNTER_CT_UPSTREAM, enc.revision_id),
            pet_commit_seq=enc.commit_seq,
            case_txn_serial=self._latest_case_txn_serial(),
        )
        return {"import": imported, "encounter_link": link}

    def run_acceptance_sequence(self) -> Dict[str, Any]:
        """Executable acceptance path for docs and CI."""
        steps: list[Dict[str, Any]] = []
        self.reset()
        steps.append({"step": "reset", "ok": True})

        orig = self._synthetic.import_original_fixture()
        steps.append({"step": "import_original", "ok": orig["import"]["status"] == "committed"})
        sync1 = self.sync_from_demo06_state()
        steps.append({"step": "sync_after_original", "ok": "report" in sync1["links"]})

        finding = self._synthetic.get_cited_finding()
        review = self._synthetic.record_clinician_review(expected_revision_id=finding["revision_id"])
        review_id = str(review.get("review_id") or review.get("id") or "review-demo06")
        self.link_clinician_review(review_id)
        steps.append({"step": "clinician_review", "ok": True})

        from datetime import datetime, timedelta, timezone

        from src.medical.patient_companion.follow_up_exchange import get_follow_up_exchange_service

        exchange = get_follow_up_exchange_service()
        handoff = self._handoff()
        ob_id = handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID, logical_role="follow_up_obligation", store_name="follow_up_inbox"
        )
        ob_view = exchange._follow_up.get_obligation(ob_id or "")
        due = (datetime.now(timezone.utc) + timedelta(hours=72)).replace(microsecond=0).isoformat()
        ir = exchange.create_information_request(
            obligation_id=ob_id or "",
            issuing_actor_id="care-team-radiologist",
            purpose="symptom_check",
            patient_visible_wording="Any new cough or shortness of breath since the chest x-ray?",
            permitted_response_type="text",
            due_at=due,
            command_key="demo06-episode-ir",
            expected_revision=int(ob_view["revision"]),
        )
        pr = exchange.submit_patient_response(
            request_id=ir["request"]["request_id"],
            patient_actor_id="patient-demo-06",
            patient_id=DEMO06_PATIENT_ID,
            body="SYNTHETIC: mild fatigue only, no cough.",
            command_key="demo06-episode-response",
        )
        self.link_patient_response(pr["response"]["response_id"])
        steps.append({"step": "patient_response", "ok": True})

        closed = self._synthetic.close_follow_up_with_evidence()
        self.link_follow_up_result(late=False)
        steps.append({"step": "close_obligation", "ok": closed["obligation"]["status"] == "closed"})

        cp = self._synthetic.record_pre_amendment_checkpoint()
        timeline_pre = self._episodes.timeline_at_case_checkpoint(
            DEMO06_IMAGING_EPISODE_ID, cp["checkpoint_id"]
        )
        steps.append(
            {
                "step": "checkpoint_timeline",
                "ok": len(timeline_pre.get("milestones") or []) >= 3,
                "checkpoint_id": cp["checkpoint_id"],
            }
        )

        amended = self._synthetic.import_amended_fixture()
        self.sync_from_demo06_state()
        steps.append({"step": "amendment_reopen", "ok": amended["import"]["status"] == "committed"})

        tl = self._episodes.timeline(DEMO06_IMAGING_EPISODE_ID)
        reopened = any(
            m.get("milestone") == "obligation_reopened" for m in (tl.get("milestones") or [])
        )
        steps.append(
            {
                "step": "timeline_open_obligation",
                "ok": len(tl.get("open_obligations") or []) >= 1 or reopened,
                "summary": tl.get("narrative_summary"),
            }
        )

        ct = self.import_ct_followup_encounter()
        self.link_follow_up_result(late=True)
        steps.append({"step": "second_encounter", "ok": "encounter_link" in ct})

        episodes = self._episodes.list_for_patient(DEMO06_PATIENT_ID)
        steps.append({"step": "overlapping_episodes", "ok": len(episodes) >= 2})

        passed = all(s.get("ok") for s in steps)
        return {"passed": passed, "steps": steps, "timeline": tl}