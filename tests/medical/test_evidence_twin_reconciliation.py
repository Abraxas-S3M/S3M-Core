"""Patient Evidence Twin cross-source reconciliation tests (synthetic fixtures only)."""

from __future__ import annotations

from src.medical.evidence_twin.fixtures import (
    CASE_AMBIGUOUS,
    CASE_VERIFIED,
    FEED_LAB_A,
    FEED_LAB_B,
    INTERNAL_PATIENT_AMBIGUOUS,
    INTERNAL_PATIENT_VERIFIED,
    TENANT_ALPHA,
    TENANT_BETA,
    feed_case_ambiguous_creatinine,
    feed_case_verified_hba1c,
)
from src.medical.evidence_twin.service import PatientEvidenceTwinService
from src.medical.orchestrator import MedxOrchestrator


def _svc() -> PatientEvidenceTwinService:
    s = PatientEvidenceTwinService()
    return s


def _verified_rels(svc: PatientEvidenceTwinService):
    return svc.relationships_for_patient(
        tenant_id=TENANT_ALPHA, internal_patient_id=INTERNAL_PATIENT_VERIFIED
    )


def test_trusted_namespaced_shared_event_auto_confirmed() -> None:
    svc = _svc()
    out = svc.deliver_deterministic_case(CASE_VERIFIED)
    rels = _verified_rels(svc)
    confirmed = [r for r in rels if r["status"] == "confirmed"]
    assert len(confirmed) >= 1
    assert "shared_event_identifier" in confirmed[0]["reason_codes"]
    assert confirmed[0]["explanation"]
    assert out["delivery_order"] == "feed_a_first"


def test_feed_delivery_order_does_not_change_confirmed_outcome() -> None:
    svc_a = _svc()
    svc_a.deliver_deterministic_case(CASE_VERIFIED, feed_b_first=False)
    confirmed_a = [r for r in _verified_rels(svc_a) if r["status"] == "confirmed"][0]

    svc_b = _svc()
    svc_b.deliver_deterministic_case(CASE_VERIFIED, feed_b_first=True)
    confirmed_b = [r for r in _verified_rels(svc_b) if r["status"] == "confirmed"][0]

    assert confirmed_a["relationship_id"] == confirmed_b["relationship_id"]
    assert confirmed_a["quantity_resolution"] == confirmed_b["quantity_resolution"]


def test_similar_unrelated_events_stay_proposed_for_review() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_AMBIGUOUS)
    rels = svc.relationships_for_patient(
        tenant_id=TENANT_ALPHA, internal_patient_id=INTERNAL_PATIENT_AMBIGUOUS
    )
    assert len(rels) == 1
    assert rels[0]["status"] == "proposed"
    assert "similarity_insufficient_identity" in rels[0]["reason_codes"]


def test_contradictory_values_review_required() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_VERIFIED)
    contra = [
        r
        for r in _verified_rels(svc)
        if r["quantity_resolution"] == "unresolved_contradiction_preserved"
    ]
    assert len(contra) == 1
    assert contra[0]["status"] == "proposed"


def test_incompatible_units_unresolved_state() -> None:
    svc = _svc()
    out = svc.ingest_incompatible_units_demo()
    bad = [
        r
        for r in out["relationships"]
        if r.get("quantity_resolution") == "unresolved_incompatible_units"
    ]
    assert bad


def test_source_correction_creates_amendment_linked_to_prior_decision() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_VERIFIED)
    contra = [
        r
        for r in _verified_rels(svc)
        if r["quantity_resolution"] == "unresolved_contradiction_preserved"
    ][0]
    left = svc.store.get_resource(contra["left_scoped_key"])
    right = svc.store.get_resource(contra["right_scoped_key"])
    assert left and right
    svc.review_confirm(
        relationship_id=contra["relationship_id"],
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
        reviewer_id="rev-1",
        left_version=left.source_version,
        right_version=right.source_version,
        finding_id="finding-hba1c-contra",
    )
    amended = svc.apply_correction(CASE_VERIFIED, contra["relationship_id"])
    assert amended["relationship"]["status"] in {"confirmed", "amendment_pending_review"}
    assert "source_amendment_requires_re_review" in amended["relationship"]["reason_codes"]
    assert amended["change_brief_impacts"]


def test_link_reversal_propagates_change_brief() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_VERIFIED)
    rel = [r for r in _verified_rels(svc) if r["status"] == "confirmed"][0]
    left = svc.store.get_resource(rel["left_scoped_key"])
    right = svc.store.get_resource(rel["right_scoped_key"])
    assert left and right
    svc.review_confirm(
        relationship_id=rel["relationship_id"],
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
        reviewer_id="rev-1",
        left_version=left.source_version,
        right_version=right.source_version,
        finding_id="finding-hba1c-shared",
    )
    rev = svc.review_reverse(
        relationship_id=rel["relationship_id"],
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
        reviewer_id="rev-1",
        left_version=left.source_version,
        right_version=right.source_version,
    )
    assert rev["relationship"]["status"] == "reversed"
    assert rev["change_brief_impacts"]
    assert rev["change_brief_impacts"][0]["finding_id"] == "finding-hba1c-shared"


def test_repeat_delivery_after_human_rejection_preserves_decision() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_AMBIGUOUS)
    rel = svc.relationships_for_patient(
        tenant_id=TENANT_ALPHA, internal_patient_id=INTERNAL_PATIENT_AMBIGUOUS
    )[0]
    left = svc.store.get_resource(rel["left_scoped_key"])
    right = svc.store.get_resource(rel["right_scoped_key"])
    assert left and right
    svc.review_reject(
        relationship_id=rel["relationship_id"],
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_AMBIGUOUS,
        granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
        reviewer_id="rev-2",
        left_version=left.source_version,
        right_version=right.source_version,
    )
    feed_a, feed_b = feed_case_ambiguous_creatinine()
    svc.ingest_feed(feed_a)
    svc.ingest_feed(feed_b)
    still_rejected = [
        r
        for r in svc.relationships_for_patient(
            tenant_id=TENANT_ALPHA, internal_patient_id=INTERNAL_PATIENT_AMBIGUOUS
        )
        if r["status"] == "rejected"
    ]
    assert len(still_rejected) == 1
    auto_confirmed = [r for r in still_rejected if r["status"] == "confirmed"]
    assert not auto_confirmed


def test_access_revocation_hides_peer_metadata() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_VERIFIED)
    rel = [r for r in _verified_rels(svc) if r["status"] == "confirmed"][0]
    detail = svc.evidence_detail(
        rel["left_scoped_key"],
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        granted_feed_ids={FEED_LAB_A},
    )
    assert detail["reconciliation"]["mode"] == "standalone_source"
    assert detail["reconciliation"]["cross_source_metadata_withheld"] is True


def test_identical_ids_different_tenants_isolated() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_VERIFIED)
    alpha_rels = _verified_rels(svc)
    svc.ingest_tenant_collision_demo()
    beta_resources = svc.search_candidates(
        tenant_id=TENANT_BETA,
        internal_patient_id="urn:medx:internal:patient:beta-other",
        granted_feed_ids={FEED_LAB_A},
    )
    assert beta_resources
    cross = [
        r
        for r in alpha_rels
        if TENANT_BETA in str(r)
    ]
    assert not cross


def test_candidate_search_is_patient_scoped() -> None:
    svc = _svc()
    svc.deliver_deterministic_case(CASE_VERIFIED)
    scoped = svc.search_candidates(
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
    )
    other = svc.search_candidates(
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_AMBIGUOUS,
        granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
    )
    assert len(scoped) >= 4
    assert len(other) == 0


def test_handoff_includes_verified_and_ambiguous_examples() -> None:
    svc = _svc()
    handoff = svc.handoff_examples()
    assert handoff["case_verified_link"]["relationship"]["status"] == "confirmed"
    assert handoff["case_ambiguous_review"]["relationship"]["status"] == "proposed"


def test_orchestrator_pet_routes_smoke() -> None:
    orch = MedxOrchestrator()
    denied = orch.pet_review(
        action="confirm",
        relationship_id="rel-none",
        role="medx_demo",
        tenant_id=TENANT_ALPHA,
        internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        reviewer_id="x",
        left_version="v1",
        right_version="v1",
    )
    assert denied["error"] == "role_denied"
    handoff = orch.pet_handoff(role="clinician")
    assert "case_verified_link" in handoff
