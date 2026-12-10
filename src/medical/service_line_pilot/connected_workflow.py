"""Connected service-line workflow on authoritative demo06 + hospital launch."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from src.medical.fhir.intake import load_fixture_envelope
from src.medical.follow_up.service import get_follow_up_inbox_service
from src.medical.hospital_acceptance.clinical_handoff import ClinicalHandoffStore
from src.medical.hospital_acceptance.grant_surfaces import probe_revoked_source_surfaces
from src.medical.hospital_acceptance.scoped_export import build_clinician_reviewed_export
from src.medical.hospital_acceptance.site_contract import SiteContract
from src.medical.patient_companion.follow_up_exchange import build_follow_up_exchange_service
from src.medical.pilot.clinician_track import ClinicianTrackRunner
from src.medical.service_line_pilot.shift_coverage import exercise_shift_coverage
from src.medical.synthetic_case.constants import (
    DEMO06_PATIENT_ID,
    FIXTURE_ORIGINAL,
    WORKFLOW_FINDING_ID,
)
from src.medical.synthetic_case.service import SyntheticCaseService
from src.medical.workflow.hospital_launch import config as launch_config
from src.medical.workflow.hospital_launch.service import HospitalLaunchService
from src.medical.workflow.hospital_launch.store import HospitalLaunchStore


def run_hospital_launch_episode(*, encounter_id: str = "enc-demo06-imaging-2026-02-18") -> Dict[str, Any]:
    """Simulated EHR launch through local IdP and SMART code exchange (in-process)."""
    launch_config.load_source_patient_mappings.cache_clear()
    launch_config.load_launch_grants.cache_clear()
    launch_config.load_idp_users.cache_clear()
    HospitalLaunchStore().migrate()
    svc = HospitalLaunchService()
    clinician_id = svc.verify_idp_credentials(
        username="dr.radiologist@hospital-sim.local",
        password="synthetic-radiologist",
    )
    launch = svc.create_ehr_launch(
        iss="https://ehr.sim.local/fhir",
        encounter_id=encounter_id,
        clinician_id=clinician_id,
    )
    auth = svc.authorize_launch(launch_id=str(launch["launch"]), clinician_id=clinician_id)
    session_id, _expires, ctx = svc.exchange_code_for_session(code=str(auth["authorization_code"]))
    session = svc.session_context(session_id)
    return {
        "encounter_id": ctx.encounter_id,
        "episode_open": True,
        "patient_id": ctx.patient_id,
        "session_scope": session.get("session_scope"),
        "site_id": ctx.site_id,
        "unresolved_finding_id": ctx.unresolved_finding_id,
    }


def run_connected_clinical_path(
    case: SyntheticCaseService,
    *,
    alpha: SiteContract,
    beta: SiteContract,
    handoff_store: ClinicalHandoffStore,
    patient_locale: str = "en",
) -> Dict[str, Any]:
    """Original → review → close → checkpoint → amendment reopen → referral → shift → patient → close."""
    case.reset_case()
    launch = run_hospital_launch_episode()
    original = case.import_original_fixture()
    finding = case.get_cited_finding()
    revision_id = str(finding["revision_id"])
    review = case.record_clinician_review(expected_revision_id=revision_id)
    closed = case.close_follow_up_with_evidence()
    checkpoint = case.record_pre_amendment_checkpoint()
    amended = case.import_amended_fixture()
    state_after_amend = case.unified_state()
    obligation_status = (state_after_amend.get("follow_up_obligation") or {}).get("status")

    follow_up = get_follow_up_inbox_service()
    ob_id = case._handoff.resolve_identifier(  # noqa: SLF001 — rehearsal uses stable demo06 map
        case_id=state_after_amend["case_id"],
        logical_role="follow_up_obligation",
        store_name="follow_up_inbox",
    )
    if not ob_id:
        raise RuntimeError("obligation missing after amendment")

    export_body = build_clinician_reviewed_export(
        patient_id=DEMO06_PATIENT_ID,
        checkpoint_id=str(checkpoint["checkpoint_id"]),
        finding_detail=finding,
        review_record={
            "review_id": review.get("review_id") or review.get("id"),
            "decision": "accepted",
        },
    )
    drafted = handoff_store.draft_handoff(
        sender_site_id=alpha.site_id,
        receiver_site_id=beta.site_id,
        patient_id=DEMO06_PATIENT_ID,
        checkpoint_id=str(checkpoint["checkpoint_id"]),
        export_body=export_body,
        author_actor_id="care-team-radiologist",
    )
    handoff_store.approve(drafted["handoff_id"], approver_id="sending-attending-alpha")
    received = handoff_store.receive(
        drafted["handoff_id"],
        receiver_actor_id="receiving-attending-beta",
        idempotency_key="recv-service-line-1",
    )

    shift = exercise_shift_coverage(
        follow_up,
        obligation_id=ob_id,
        incumbent_owner_id=str(
            (state_after_amend.get("follow_up_obligation") or {}).get("accountable_owner_id")
            or "care-team-radiologist"
        ),
        covering_owner_id="dr-oncall-covering",
    )

    exchange = build_follow_up_exchange_service(
        db_path=os.environ.get("S3M_MEDX_FOLLOW_UP_DB", "data/medical/follow_up_inbox.db"),
        follow_up=follow_up,
    )
    ob_view = follow_up.get_obligation(ob_id)
    patient_body = (
        "SYNTHETIC — لا يوجد نزيف؛ السعال تحسّن."
        if (patient_locale or "en").lower().startswith("ar")
        else "SYNTHETIC — Cough improved; no hemoptysis since amended report."
    )
    info_req = exchange.create_information_request(
        obligation_id=ob_id,
        issuing_actor_id="receiving-attending-beta",
        purpose="Post-amendment symptom attestation",
        patient_visible_wording="Please confirm symptom changes after your amended imaging report.",
        permitted_response_type="text",
        due_at="2099-01-01T12:00:00+00:00",
        command_key="sl-patient-req-1",
        expected_revision=int(ob_view["revision"]),
    )
    patient_resp = exchange.submit_patient_response(
        request_id=info_req["request"]["request_id"],
        patient_actor_id="demo-patient-demo06",
        patient_id=DEMO06_PATIENT_ID,
        body=patient_body,
        command_key="sl-patient-resp-1",
    )
    exchange.clinician_review_response(
        response_id=patient_resp["response"]["response_id"],
        clinician_actor_id="receiving-attending-beta",
        review_id="sl-clinician-rev-1",
        command_key="sl-review-resp-1",
        expected_obligation_revision=int(patient_resp["obligation"]["revision"]),
    )
    final_close = case.close_follow_up_with_evidence(actor_id="receiving-attending-beta")

    history = case.historical_snapshot_at_checkpoint(str(checkpoint["checkpoint_id"]))
    referral_replay = {
        "checkpoint_id": checkpoint["checkpoint_id"],
        "handoff_id": drafted["handoff_id"],
        "handoff_state": received.get("state"),
        "timeline_entries": len((history.get("chart") or {}).get("timeline") or []),
        "clinician_reviews_at_checkpoint": bool((history.get("chart") or {}).get("clinician_reviews")),
    }
    return {
        "hospital_launch": launch,
        "import_original": original.get("import", {}).get("status"),
        "cited_finding_id": WORKFLOW_FINDING_ID,
        "clinician_review": review.get("review_id") or review.get("id"),
        "obligation_closed_before_amendment": closed.get("obligation", {}).get("status"),
        "checkpoint_id": checkpoint["checkpoint_id"],
        "import_amended": amended.get("import", {}).get("status"),
        "obligation_reopened": obligation_status == "open",
        "referral_handoff_id": drafted["handoff_id"],
        "shift_coverage": shift,
        "patient_locale": patient_locale,
        "patient_response_recorded": patient_resp["response"]["response_id"],
        "task_closed_with_evidence": final_close.get("obligation", {}).get("status"),
        "checkpoint_reconstruction": referral_replay,
    }


def run_site_isolation_probe() -> Dict[str, Any]:
    from src.medical.pilot.research_store import get_research_store, load_research_fixtures

    store = get_research_store()
    for row in load_research_fixtures():
        store.register_aggregate(row)
    alpha = store.site_isolated_view(site_id="research-site-alpha", cohort_id="cohort-demo06-pulm-nodule")
    beta = store.site_isolated_view(site_id="research-site-beta", cohort_id="cohort-demo06-pulm-nodule")
    return {
        "alpha_site": alpha.get("site_id"),
        "beta_site": beta.get("site_id"),
        "isolated": alpha.get("found")
        and beta.get("found")
        and alpha["aggregate"]["site_id"] != beta["aggregate"]["site_id"],
    }


def run_interrupted_import_recovery(case: SyntheticCaseService) -> Dict[str, Any]:
    case.reset_case()
    env = load_fixture_envelope(str(FIXTURE_ORIGINAL))
    case.import_envelope(env, process_handoff=False)
    partial = case.process_pending_handoffs(stop_after="pet_source_revision")
    case._handoff.requeue_failed(consumer="pet_source_revision")
    recovered = case.process_pending_handoffs()
    return {
        "partial": partial,
        "recovered": recovered,
        "ok": partial.get("failed", 0) >= 1
        and recovered.get("completed", 0) >= 1
        and recovered.get("pending", 0) == 0,
    }


def run_grant_revocation_probe(
    case: SyntheticCaseService,
    *,
    checkpoint_id: str,
    finding: Dict[str, Any],
    review_stub: Dict[str, Any],
) -> Dict[str, Any]:
    return probe_revoked_source_surfaces(
        case,
        checkpoint_id=checkpoint_id,
        finding_detail=finding,
        review_record=review_stub,
    )