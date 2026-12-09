"""Change Brief impact propagation when reconciled links affect findings."""

from __future__ import annotations

import uuid
from typing import List

from src.medical.evidence_twin.models import ChangeBriefImpact, ProposedRelationship
from src.medical.evidence_twin.store import PatientEvidenceStore


class ImpactPropagator:
    def __init__(self, store: PatientEvidenceStore) -> None:
        self._store = store
        self._finding_links: dict[str, List[str]] = {}

    def register_finding_link(self, rel: ProposedRelationship, finding_id: str) -> None:
        self._finding_links.setdefault(rel.relationship_id, []).append(finding_id)
        if finding_id not in rel.influenced_finding_ids:
            rel.influenced_finding_ids.append(finding_id)

    def propagate_reversal(self, rel: ProposedRelationship) -> List[ChangeBriefImpact]:
        impacts: List[ChangeBriefImpact] = []
        for finding_id in rel.influenced_finding_ids:
            impact = ChangeBriefImpact(
                impact_id=f"imp-{uuid.uuid4().hex[:10]}",
                relationship_id=rel.relationship_id,
                finding_id=finding_id,
                change_type="reversal",
                summary=(
                    f"Reversed cross-source link {rel.relationship_id} invalidated finding {finding_id}"
                ),
            )
            self._store.add_impact(impact)
            impacts.append(impact)
        return impacts

    def propagate_correction(
        self, rel: ProposedRelationship, *, summary: str
    ) -> List[ChangeBriefImpact]:
        impacts: List[ChangeBriefImpact] = []
        for finding_id in rel.influenced_finding_ids:
            impact = ChangeBriefImpact(
                impact_id=f"imp-{uuid.uuid4().hex[:10]}",
                relationship_id=rel.relationship_id,
                finding_id=finding_id,
                change_type="correction",
                summary=summary,
            )
            self._store.add_impact(impact)
            impacts.append(impact)
        return impacts

    def change_brief_entries(self) -> List[dict]:
        return [i.to_dict() for i in self._store.impacts]