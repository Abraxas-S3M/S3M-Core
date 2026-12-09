"""Reviewer actions — confirm, reject, reverse with version and permission checks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Optional

from src.medical.evidence_twin.access import reviewer_may_act_on_pair
from src.medical.evidence_twin.constants import (
    REASON_REVIEWER_CONFIRMED,
    REASON_REVIEWER_REJECTED,
    REASON_REVIEWER_REVERSED,
)
from src.medical.evidence_twin.impact import ImpactPropagator
from src.medical.evidence_twin.models import ProposedRelationship, ReviewDecision
from src.medical.evidence_twin.reconciliation import ReconciliationEngine
from src.medical.evidence_twin.store import PatientEvidenceStore


class ReviewActionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ReviewService:
    def __init__(self, store: PatientEvidenceStore) -> None:
        self._store = store
        self._impact = ImpactPropagator(store)

    def _get_relationship(self, relationship_id: str) -> ProposedRelationship:
        rel = self._store.relationships.get(relationship_id)
        if rel is None:
            raise ReviewActionError("not_found", "relationship not found")
        return rel

    def _version_check(
        self,
        rel: ProposedRelationship,
        *,
        left_version: str,
        right_version: str,
    ) -> None:
        lv = rel.source_versions.get(rel.left_scoped_key)
        rv = rel.source_versions.get(rel.right_scoped_key)
        if lv != left_version or rv != right_version:
            raise ReviewActionError(
                "version_mismatch",
                "source version mismatch; refresh before review action",
            )

    def _idempotent_decision(
        self, rel: ProposedRelationship, action: str, reviewer_id: str
    ) -> Optional[ReviewDecision]:
        """Preserve reviewer decisions across retries (same action + versions)."""
        for d in self._store.decisions_for_relationship(rel.relationship_id):
            if d.action == action and d.reviewer_id == reviewer_id:
                left = self._store.get_resource(rel.left_scoped_key)
                right = self._store.get_resource(rel.right_scoped_key)
                if left and right:
                    if (
                        d.left_source_version == left.source_version
                        and d.right_source_version == right.source_version
                    ):
                        return d
        return None

    def confirm(
        self,
        relationship_id: str,
        *,
        tenant_id: str,
        internal_patient_id: str,
        granted_feed_ids: set[str],
        reviewer_id: str,
        left_version: str,
        right_version: str,
        finding_id: Optional[str] = None,
    ) -> Dict[str, object]:
        rel = self._get_relationship(relationship_id)
        if rel.tenant_id != tenant_id or rel.internal_patient_id != internal_patient_id:
            raise ReviewActionError("scope_denied", "tenant or patient scope denied")
        left = self._store.get_resource(rel.left_scoped_key)
        right = self._store.get_resource(rel.right_scoped_key)
        if not reviewer_may_act_on_pair(
            left,
            right,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        ):
            raise ReviewActionError("permission_denied", "missing access to one or both sources")
        self._version_check(rel, left_version=left_version, right_version=right_version)
        existing = self._idempotent_decision(rel, "confirm", reviewer_id)
        if existing:
            return {"decision": existing.to_dict(), "relationship": rel.to_dict(), "idempotent": True}
        decision = ReviewDecision(
            decision_id=ReconciliationEngine.new_decision_id(),
            relationship_id=rel.relationship_id,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            action="confirm",
            reviewer_id=reviewer_id,
            reason_code=REASON_REVIEWER_CONFIRMED,
            left_source_version=left_version,
            right_source_version=right_version,
            prior_decision_id=rel.prior_decision_id,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        rel.status = "confirmed"
        if finding_id:
            rel.influenced_finding_ids.append(finding_id)
            self._impact.register_finding_link(rel, finding_id)
        self._store.add_decision(decision)
        return {"decision": decision.to_dict(), "relationship": rel.to_dict(), "idempotent": False}

    def reject(
        self,
        relationship_id: str,
        *,
        tenant_id: str,
        internal_patient_id: str,
        granted_feed_ids: set[str],
        reviewer_id: str,
        left_version: str,
        right_version: str,
    ) -> Dict[str, object]:
        rel = self._get_relationship(relationship_id)
        if rel.tenant_id != tenant_id or rel.internal_patient_id != internal_patient_id:
            raise ReviewActionError("scope_denied", "tenant or patient scope denied")
        left = self._store.get_resource(rel.left_scoped_key)
        right = self._store.get_resource(rel.right_scoped_key)
        if not reviewer_may_act_on_pair(
            left,
            right,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        ):
            raise ReviewActionError("permission_denied", "missing access to one or both sources")
        self._version_check(rel, left_version=left_version, right_version=right_version)
        existing = self._idempotent_decision(rel, "reject", reviewer_id)
        if existing:
            return {"decision": existing.to_dict(), "relationship": rel.to_dict(), "idempotent": True}
        decision = ReviewDecision(
            decision_id=ReconciliationEngine.new_decision_id(),
            relationship_id=rel.relationship_id,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            action="reject",
            reviewer_id=reviewer_id,
            reason_code=REASON_REVIEWER_REJECTED,
            left_source_version=left_version,
            right_source_version=right_version,
            prior_decision_id=rel.prior_decision_id,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        rel.status = "rejected"
        self._store.add_decision(decision)
        return {"decision": decision.to_dict(), "relationship": rel.to_dict(), "idempotent": False}

    def reverse(
        self,
        relationship_id: str,
        *,
        tenant_id: str,
        internal_patient_id: str,
        granted_feed_ids: set[str],
        reviewer_id: str,
        left_version: str,
        right_version: str,
    ) -> Dict[str, object]:
        rel = self._get_relationship(relationship_id)
        if rel.status != "confirmed":
            raise ReviewActionError("invalid_state", "only confirmed links may be reversed")
        left = self._store.get_resource(rel.left_scoped_key)
        right = self._store.get_resource(rel.right_scoped_key)
        if not reviewer_may_act_on_pair(
            left,
            right,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        ):
            raise ReviewActionError("permission_denied", "missing access to one or both sources")
        self._version_check(rel, left_version=left_version, right_version=right_version)
        decision = ReviewDecision(
            decision_id=ReconciliationEngine.new_decision_id(),
            relationship_id=rel.relationship_id,
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            action="reverse",
            reviewer_id=reviewer_id,
            reason_code=REASON_REVIEWER_REVERSED,
            left_source_version=left_version,
            right_source_version=right_version,
            prior_decision_id=rel.prior_decision_id,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        rel.status = "reversed"
        impacts = self._impact.propagate_reversal(rel)
        self._store.add_decision(decision)
        return {
            "decision": decision.to_dict(),
            "relationship": rel.to_dict(),
            "change_brief_impacts": [i.to_dict() for i in impacts],
        }