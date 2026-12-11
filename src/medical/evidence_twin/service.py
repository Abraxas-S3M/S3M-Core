"""Patient Evidence Twin service facade — synthetic dual-feed reconciliation."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, List, Optional, Set

from src.medical.evidence_twin.access import filter_visible_resources
from src.medical.evidence_twin.fixtures import (
    CASE_AMBIGUOUS,
    CASE_VERIFIED,
    FEED_LAB_A,
    FEED_LAB_B,
    INTERNAL_PATIENT_AMBIGUOUS,
    INTERNAL_PATIENT_VERIFIED,
    TENANT_ALPHA,
    curated_patient_mappings,
    feed_case_ambiguous_creatinine,
    feed_case_verified_hba1c,
    feed_case_verified_hba1c_correction,
    feed_incompatible_units_pair,
    tenant_collision_resource,
)
from src.medical.evidence_twin.impact import ImpactPropagator
from src.medical.evidence_twin.models import SourceResourceIdentity
from src.medical.evidence_twin.reconciliation import ReconciliationEngine
from src.medical.evidence_twin.review import ReviewActionError, ReviewService
from src.medical.evidence_twin.store import PatientEvidenceStore
from src.medical.evidence_twin.timeline import build_evidence_timeline, evidence_detail_for_viewer


class PatientEvidenceTwinService:
    """Tenant- and patient-scoped PET operations for MEDX synthetic evaluation."""

    def __init__(self) -> None:
        self._store = PatientEvidenceStore()
        self._engine = ReconciliationEngine(self._store)
        self._review = ReviewService(self._store)
        self._impact = ImpactPropagator(self._store)
        self._store.load_mappings(curated_patient_mappings())

    def reset(self) -> None:
        self._store = PatientEvidenceStore()
        self._engine = ReconciliationEngine(self._store)
        self._review = ReviewService(self._store)
        self._impact = ImpactPropagator(self._store)
        self._store.load_mappings(curated_patient_mappings())

    def ingest_feed(self, resources: List[SourceResourceIdentity]) -> Dict[str, Any]:
        touched = self._engine.ingest_resources(resources)
        created: List[Dict[str, Any]] = []
        for pid in touched:
            for rel in self._engine.reconcile_patient(
                tenant_id=resources[0].tenant_id if resources else TENANT_ALPHA,
                internal_patient_id=pid,
            ):
                created.append(rel.to_dict())
        return {"ingested": len(resources), "relationships_created": created}

    def deliver_deterministic_case(
        self, case_id: str, *, feed_b_first: bool = False
    ) -> Dict[str, Any]:
        """
        Deliver two feeds for the same synthetic case. Order flag proves delivery order
        does not change confirmed link outcome for the shared-event pair.
        """
        if case_id == CASE_VERIFIED:
            feed_a, feed_b = feed_case_verified_hba1c()
            internal = INTERNAL_PATIENT_VERIFIED
        elif case_id == CASE_AMBIGUOUS:
            feed_a, feed_b = feed_case_ambiguous_creatinine()
            internal = INTERNAL_PATIENT_AMBIGUOUS
        else:
            return {"error": "unknown_case", "case_id": case_id}

        order = (feed_b, feed_a) if feed_b_first else (feed_a, feed_b)
        results = []
        for batch in order:
            results.append(self.ingest_feed(batch))
        timeline = self.evidence_timeline(
            tenant_id=TENANT_ALPHA,
            internal_patient_id=internal,
            granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
        )
        return {
            "case_id": case_id,
            "delivery_order": "feed_b_first" if feed_b_first else "feed_a_first",
            "ingest_results": results,
            "relationships": [
                r.to_dict()
                for r in self._store.relationships.values()
                if r.internal_patient_id == internal
            ],
            "evidence_timeline": timeline,
        }

    def search_candidates(
        self,
        *,
        tenant_id: str,
        internal_patient_id: str,
        feed_id: Optional[str] = None,
        granted_feed_ids: Set[str],
    ) -> List[Dict[str, Any]]:
        keys = self._store.candidate_keys(
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            feed_id=feed_id,
        )
        resources = [self._store.get_resource(k) for k in keys]
        resources = [r for r in resources if r is not None]
        visible = filter_visible_resources(
            resources,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        )
        return [r.to_dict() for r in visible]

    def relationships_for_patient(
        self, *, tenant_id: str, internal_patient_id: str
    ) -> List[Dict[str, Any]]:
        return [
            r.to_dict()
            for r in self._store.relationships.values()
            if r.tenant_id == tenant_id and r.internal_patient_id == internal_patient_id
        ]

    def evidence_timeline(
        self,
        *,
        tenant_id: str,
        internal_patient_id: str,
        granted_feed_ids: Set[str],
    ) -> List[Dict[str, Any]]:
        timeline = build_evidence_timeline(
            self._store,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        )
        from src.medical.patient_inputs.service import get_patient_inputs_service

        return get_patient_inputs_service().evidence_timeline_for_patient(
            tenant_id=tenant_id,
            patient_id=internal_patient_id,
            base_timeline=timeline,
        )

    def evidence_detail(
        self,
        scoped_key: str,
        *,
        tenant_id: str,
        internal_patient_id: str,
        granted_feed_ids: Set[str],
    ) -> Dict[str, Any]:
        return evidence_detail_for_viewer(
            self._store,
            scoped_key,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        )

    def apply_correction(self, case_id: str, relationship_id: str) -> Dict[str, Any]:
        if case_id != CASE_VERIFIED:
            return {"error": "unsupported_case"}
        updated = feed_case_verified_hba1c_correction()
        rel = self._engine.apply_source_amendment(updated, prior_relationship_id=relationship_id)
        if rel is None:
            return {"error": "amendment_failed"}
        impacts = self._impact.propagate_correction(
            rel,
            summary="Source amendment aligned contradictory HbA1c values after feed B correction v2",
        )
        return {
            "relationship": rel.to_dict(),
            "change_brief_impacts": [i.to_dict() for i in impacts],
        }

    def review_confirm(self, **kwargs: Any) -> Dict[str, Any]:
        try:
            return self._review.confirm(**kwargs)
        except ReviewActionError as exc:
            return {"error": exc.code, "message": str(exc)}

    def review_reject(self, **kwargs: Any) -> Dict[str, Any]:
        try:
            return self._review.reject(**kwargs)
        except ReviewActionError as exc:
            return {"error": exc.code, "message": str(exc)}

    def review_reverse(self, **kwargs: Any) -> Dict[str, Any]:
        try:
            return self._review.reverse(**kwargs)
        except ReviewActionError as exc:
            return {"error": exc.code, "message": str(exc)}

    def ingest_incompatible_units_demo(self) -> Dict[str, Any]:
        left, right = feed_incompatible_units_pair()
        self.ingest_feed([left, right])
        rels = self.relationships_for_patient(
            tenant_id=TENANT_ALPHA, internal_patient_id=INTERNAL_PATIENT_VERIFIED
        )
        return {"relationships": rels}

    def ingest_tenant_collision_demo(self) -> Dict[str, Any]:
        collision = tenant_collision_resource()
        self.ingest_feed([collision])
        return {"ingested_resource": collision.to_dict()}

    def change_brief(self) -> List[Dict[str, Any]]:
        return self._impact.change_brief_entries()

    def handoff_examples(self) -> Dict[str, Any]:
        """Two synthetic cases for operator handoff: one verified, one ambiguous."""
        self.reset()
        verified = self.deliver_deterministic_case(CASE_VERIFIED, feed_b_first=False)
        shared_rel = _pick_relationship(
            self._store, INTERNAL_PATIENT_VERIFIED, status="confirmed"
        )

        self.reset()
        ambiguous = self.deliver_deterministic_case(CASE_AMBIGUOUS, feed_b_first=False)
        ambig_rel = _pick_relationship(
            self._store, INTERNAL_PATIENT_AMBIGUOUS, status="proposed"
        )

        return {
            "synthetic_label": "SYNTHETIC — NOT REAL PATIENT DATA",
            "case_verified_link": {
                "case_id": CASE_VERIFIED,
                "internal_patient_id": INTERNAL_PATIENT_VERIFIED,
                "summary": "Shared event identifier across feed A/B; auto-confirmed when values align.",
                "relationship": shared_rel.to_dict() if shared_rel else None,
                "delivery": verified,
            },
            "case_ambiguous_review": {
                "case_id": CASE_AMBIGUOUS,
                "internal_patient_id": INTERNAL_PATIENT_AMBIGUOUS,
                "summary": "Similar creatinine same timestamp; incompatible units; awaits human review.",
                "relationship": ambig_rel.to_dict() if ambig_rel else None,
                "delivery": ambiguous,
            },
        }

    @property
    def store(self) -> PatientEvidenceStore:
        return self._store


def _pick_relationship(store: PatientEvidenceStore, internal_patient_id: str, status: str):
    for rel in store.relationships.values():
        if rel.internal_patient_id == internal_patient_id and rel.status == status:
            return rel
    return None


@lru_cache(maxsize=1)
def get_pet_service() -> PatientEvidenceTwinService:
    return PatientEvidenceTwinService()
