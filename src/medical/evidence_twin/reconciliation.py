"""Core reconciliation — ingest feeds, propose links, auto-confirm when policy allows."""

from __future__ import annotations

import hashlib
import uuid
from typing import List, Optional

from src.medical.evidence_twin.constants import (
    MATCHING_RULE_VERSION,
    REASON_DUPLICATE_BOUND,
    REASON_SOURCE_AMENDMENT,
)
from src.medical.evidence_twin.matching import evaluate_pair
from src.medical.evidence_twin.models import ProposedRelationship, SourceResourceIdentity
from src.medical.evidence_twin.quantities import compare_quantities
from src.medical.evidence_twin.store import PatientEvidenceStore

_MAX_PROPOSALS_PER_INGEST = 32


def _relationship_id(left: str, right: str, rule: str) -> str:
    a, b = sorted((left, right))
    digest = hashlib.sha256(f"{a}|{b}|{rule}".encode()).hexdigest()[:16]
    return f"rel-{digest}"


class ReconciliationEngine:
    def __init__(self, store: PatientEvidenceStore) -> None:
        self._store = store

    def ingest_resources(self, resources: List[SourceResourceIdentity]) -> List[str]:
        """Persist source identities; return internal patient ids touched."""
        touched: List[str] = []
        for res in resources:
            internal = self._store.resolve_internal_patient(
                res.tenant_id, res.feed_id, res.patient_source_id
            )
            if internal is None:
                internal = str(res.payload.get("_internal_patient_id") or "")
            if not internal:
                continue
            self._store.upsert_resource(res, internal)
            if internal not in touched:
                touched.append(internal)
        return touched

    def reconcile_patient(
        self, *, tenant_id: str, internal_patient_id: str
    ) -> List[ProposedRelationship]:
        """Scoped candidate search within tenant+patient; bound duplicate proposals."""
        keys = self._store.candidate_keys(
            tenant_id=tenant_id, internal_patient_id=internal_patient_id
        )
        resources = [self._store.get_resource(k) for k in keys]
        resources = [r for r in resources if r is not None]
        created: List[ProposedRelationship] = []
        proposals = 0
        for i, left in enumerate(resources):
            for right in resources[i + 1 :]:
                if proposals >= _MAX_PROPOSALS_PER_INGEST:
                    break
                if left.feed_id == right.feed_id:
                    continue
                if self._store.has_relationship_pair(left.scoped_key, right.scoped_key):
                    continue
                if _pair_rejected_by_reviewer(self._store, left.scoped_key, right.scoped_key):
                    continue
                disposition, codes, explanation = evaluate_pair(left, right)
                if disposition == "no_match":
                    continue
                field = "hba1c" if left.payload.get("loinc") == "4548-4" else "creatinine"
                qres, qdetail = compare_quantities(
                    left.payload, right.payload, clinical_field=field
                )
                rel_id = _relationship_id(
                    left.scoped_key, right.scoped_key, MATCHING_RULE_VERSION
                )
                status = "proposed"
                if disposition == "auto_confirmed_candidate":
                    status = "confirmed"
                rel = ProposedRelationship(
                    relationship_id=rel_id,
                    tenant_id=tenant_id,
                    internal_patient_id=internal_patient_id,
                    left_scoped_key=left.scoped_key,
                    right_scoped_key=right.scoped_key,
                    status=status,  # type: ignore[arg-type]
                    matching_rule_version=MATCHING_RULE_VERSION,
                    reason_codes=list(codes),
                    explanation=explanation,
                    quantity_resolution=qres,
                    quantity_detail=qdetail,
                    source_versions={
                        left.scoped_key: left.source_version,
                        right.scoped_key: right.source_version,
                    },
                )
                if self._store.has_relationship_pair(left.scoped_key, right.scoped_key):
                    rel.reason_codes.append(REASON_DUPLICATE_BOUND)
                    continue
                self._store.add_relationship(rel)
                created.append(rel)
                proposals += 1
        return created

    def apply_source_amendment(
        self, updated: SourceResourceIdentity, *, prior_relationship_id: str
    ) -> Optional[ProposedRelationship]:
        """New source version may reopen review while preserving prior decision chain."""
        internal = self._store.resolve_internal_patient(
            updated.tenant_id, updated.feed_id, updated.patient_source_id
        )
        if not internal:
            internal = str(updated.payload.get("_internal_patient_id") or "")
        self._store.upsert_resource(updated, internal)
        prior = self._store.relationships.get(prior_relationship_id)
        if prior is None:
            return None
        prior_decisions = self._store.decisions_for_relationship(prior_relationship_id)
        last_decision_id = prior_decisions[-1].decision_id if prior_decisions else None
        left = self._store.get_resource(prior.left_scoped_key)
        right = self._store.get_resource(prior.right_scoped_key)
        if left is None or right is None:
            return None
        disposition, codes, explanation = evaluate_pair(left, right)
        if disposition == "no_match":
            return None
        field = "hba1c" if left.payload.get("loinc") == "4548-4" else "creatinine"
        qres, qdetail = compare_quantities(left.payload, right.payload, clinical_field=field)
        new_id = _relationship_id(
            left.scoped_key,
            right.scoped_key,
            f"{MATCHING_RULE_VERSION}:{updated.source_version}",
        )
        rel = ProposedRelationship(
            relationship_id=new_id,
            tenant_id=prior.tenant_id,
            internal_patient_id=prior.internal_patient_id,
            left_scoped_key=prior.left_scoped_key,
            right_scoped_key=prior.right_scoped_key,
            status="amendment_pending_review",
            matching_rule_version=MATCHING_RULE_VERSION,
            reason_codes=list(codes) + [REASON_SOURCE_AMENDMENT],
            explanation=explanation,
            quantity_resolution=qres,
            quantity_detail=qdetail,
            prior_decision_id=last_decision_id,
            influenced_finding_ids=list(prior.influenced_finding_ids),
            source_versions={
                prior.left_scoped_key: left.source_version,
                prior.right_scoped_key: right.source_version,
            },
        )
        if disposition == "auto_confirmed_candidate" and qres in {
            "comparable",
            "converted",
        }:
            rel.status = "confirmed"
        self._store.add_relationship(rel)
        return rel

    @staticmethod
    def new_decision_id() -> str:
        return f"dec-{uuid.uuid4().hex[:12]}"


def _pair_rejected_by_reviewer(
    store: PatientEvidenceStore, left_key: str, right_key: str
) -> bool:
    """Repeat feed delivery must not undo a human rejection for the same pair."""
    pair = tuple(sorted((left_key, right_key)))
    for rel in store.relationships.values():
        if tuple(sorted((rel.left_scoped_key, rel.right_scoped_key))) != pair:
            continue
        if rel.status == "rejected":
            return True
        for dec in store.decisions_for_relationship(rel.relationship_id):
            if dec.action == "reject":
                return True
    return False