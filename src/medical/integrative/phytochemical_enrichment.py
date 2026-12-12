"""Phytochemical mechanism hints for the interaction engine (hypothesis only — never a gate)."""

from __future__ import annotations

from typing import List

from src.medical.integrative.knowledge.models import MECHANISM_PLAUSIBILITY_LABEL
from src.medical.integrative.knowledge.service import IntegrativeKnowledgeService, get_integrative_knowledge_service
from src.medical.precision.interaction_sources import EnrichmentFinding


class PhytochemicalMechanismEnrichment:
    """Reports enzyme/transporter activities from tier-T4 phytochemistry sources."""

    enrichment_id = "phytochemical_mechanism"

    def __init__(self, knowledge: IntegrativeKnowledgeService | None = None) -> None:
        self._knowledge = knowledge or get_integrative_knowledge_service()

    def enrich(self, items: tuple[str, ...]) -> List[EnrichmentFinding]:
        out: List[EnrichmentFinding] = []
        for item in items:
            facts = self._knowledge.mechanism_facts(item)
            for fact in facts:
                target = fact.payload.get("target") or "unspecified enzyme/transporter"
                out.append(
                    EnrichmentFinding(
                        severity="info",
                        mechanism=f"enrichment:phytochemical:{target}",
                        items=(item,),
                        message=(
                            f"DRAFT — clinician review required: {MECHANISM_PLAUSIBILITY_LABEL} "
                            f"({fact.ingredient or fact.title}; {fact.provenance.source_id})"
                        ),
                        source_id=fact.provenance.source_id,
                        source_version=fact.provenance.source_version,
                        evidence_pointer=fact.provenance.url,
                    )
                )
        return out
