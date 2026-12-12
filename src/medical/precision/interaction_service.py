"""Interaction screening orchestration — licensed KB + enrichments + R2 engine."""
from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Sequence

from src.medical.platform_hooks import append_audit
from src.medical.precision.interaction_graph import Finding, InteractionReport, screen
from src.medical.integrative.phytochemical_enrichment import PhytochemicalMechanismEnrichment
from src.medical.precision.interaction_sources import (
    DailyMedLabelEnrichment,
    InteractionEnrichmentSource,
    InteractionKnowledgeBundle,
    LicensedInteractionSource,
    LiverToxLinkEnrichment,
    NihOdsDslEnrichment,
    OpenFdaLabelEnrichment,
    RecordedLicensedInteractionSource,
)

_SET_FIELDS = frozenset({"classes", "pd", "food_sensitive", "provides", "prodrug_activated_by"})


def normalize_knowledge(raw: Mapping[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Convert JSON lists into set fields expected by the R2 mechanism engine."""
    out: Dict[str, Dict[str, Any]] = {}
    for name, row in raw.items():
        item = dict(row)
        for key in _SET_FIELDS:
            if key in item and not isinstance(item[key], set):
                item[key] = set(item[key])
        out[name] = item
    return out


def _default_enrichments() -> list[InteractionEnrichmentSource]:
    return [
        DailyMedLabelEnrichment(available=False),
        OpenFdaLabelEnrichment(),
        NihOdsDslEnrichment(),
        LiverToxLinkEnrichment(),
        PhytochemicalMechanismEnrichment(),
    ]


class InteractionScreeningService:
    def __init__(
        self,
        licensed: LicensedInteractionSource | None = None,
        enrichments: Iterable[InteractionEnrichmentSource] | None = None,
    ) -> None:
        self._licensed = licensed or RecordedLicensedInteractionSource()
        self._enrichments = list(enrichments) if enrichments is not None else _default_enrichments()

    def _load_bundle(self) -> InteractionKnowledgeBundle:
        bundle = self._licensed.load()
        normalized = normalize_knowledge(bundle.knowledge)
        return InteractionKnowledgeBundle(
            knowledge=normalized,
            source_id=bundle.source_id,
            source_version=bundle.source_version,
            evidence_pointer=bundle.evidence_pointer,
        )

    def screen(
        self,
        items: Sequence[str],
        phenotypes: Mapping[str, str] | None = None,
        *,
        audit_patient_ref: str = "synthetic",
    ) -> InteractionReport:
        bundle = self._load_bundle()
        rep = screen(
            items,
            phenotypes,
            bundle.knowledge,
            source_id=bundle.source_id,
            source_version=bundle.source_version,
            evidence_pointer=bundle.evidence_pointer,
        )
        item_tuple = tuple(items)
        for enricher in self._enrichments:
            for ef in enricher.enrich(item_tuple):
                rep.findings.append(
                    Finding(
                        ef.severity,
                        ef.mechanism,
                        ef.items,
                        ef.message,
                        source_id=ef.source_id,
                        source_version=ef.source_version,
                        evidence_pointer=ef.evidence_pointer,
                    )
                )
        append_audit(
            "interactions",
            "interaction_screen",
            {
                "patient_ref": audit_patient_ref,
                "item_count": len(items),
                "finding_count": len(rep.findings),
                "max_severity": rep.max_severity,
                "source_id": bundle.source_id,
                "source_version": bundle.source_version,
            },
        )
        return rep


def get_interaction_screening_service() -> InteractionScreeningService:
    return InteractionScreeningService()
