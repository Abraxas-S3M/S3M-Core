"""Licensed and open enrichment sources for interaction screening (MX-16).

Vendor interaction databases are selected by Abraxas at deploy time; this module
defines the contract plus recorded fakes for offline pytest.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Protocol, runtime_checkable

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_RECORDED = _REPO_ROOT / "fixtures" / "medical" / "interactions" / "licensed_interaction_recorded.json"


@dataclass(frozen=True)
class InteractionKnowledgeBundle:
    """Versioned knowledge map consumed by ``interaction_graph.screen``."""

    knowledge: Mapping[str, Dict[str, Any]]
    source_id: str
    source_version: str
    evidence_pointer: str


@runtime_checkable
class LicensedInteractionSource(Protocol):
    """Production interaction vendor — must return versioned mechanism rows."""

    def load(self) -> InteractionKnowledgeBundle:
        ...


@runtime_checkable
class InteractionEnrichmentSource(Protocol):
    """Open label or reference link-outs (DailyMed, NIH ODS, LiverTox)."""

    enrichment_id: str

    def enrich(self, items: tuple[str, ...]) -> list["EnrichmentFinding"]:
        ...


@dataclass(frozen=True)
class EnrichmentFinding:
    severity: str
    mechanism: str
    items: tuple[str, ...]
    message: str
    source_id: str
    source_version: str
    evidence_pointer: str


class RecordedLicensedInteractionSource:
    """Deterministic licensed-source fake backed by a checked-in JSON fixture."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or _DEFAULT_RECORDED

    def load(self) -> InteractionKnowledgeBundle:
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        return InteractionKnowledgeBundle(
            knowledge=raw["knowledge"],
            source_id=str(raw["source_id"]),
            source_version=str(raw["source_version"]),
            evidence_pointer=str(raw["evidence_pointer"]),
        )


class DailyMedLabelEnrichment:
    """MX-05 hook: DailyMed label sections (recorded stub until knowledge connectors land)."""

    enrichment_id = "dailymed_labels"

    def __init__(self, *, available: bool = False) -> None:
        self._available = available

    def enrich(self, items: tuple[str, ...]) -> list[EnrichmentFinding]:
        if not self._available:
            return []
        out: list[EnrichmentFinding] = []
        for item in items:
            out.append(
                EnrichmentFinding(
                    severity="info",
                    mechanism="enrichment:dailymed:drug_interactions",
                    items=(item,),
                    message=f"DRAFT — clinician review required: see DailyMed drug-interactions section for {item}",
                    source_id="dailymed_open_labels",
                    source_version="recorded_stub",
                    evidence_pointer=f"https://dailymed.nlm.nih.gov/dailymed/search.cfm?labeltype=human&query={item}",
                )
            )
        return out


class NihOdsDslEnrichment:
    """NIH ODS / DSLD ingredient reference link-outs for supplements and botanicals."""

    enrichment_id = "nih_ods_dsld"

    _BOTANICAL = frozenset({"st_johns_wort", "ginkgo", "berberine", "red_yeast_rice"})

    def enrich(self, items: tuple[str, ...]) -> list[EnrichmentFinding]:
        out: list[EnrichmentFinding] = []
        for item in items:
            if item not in self._BOTANICAL:
                continue
            out.append(
                EnrichmentFinding(
                    severity="info",
                    mechanism="enrichment:ods:ingredient_profile",
                    items=(item,),
                    message=f"DRAFT — review NIH ODS/DSLD ingredient monograph for {item}",
                    source_id="nih_ods_dsld",
                    source_version="linkout_v1",
                    evidence_pointer=f"https://ods.od.nih.gov/factsheets/list-all/{item.replace('_', '')}/",
                )
            )
        return out


class OpenFdaLabelEnrichment:
    """openFDA SPL boxed_warning and drug_interactions as label evidence (MX-47)."""

    enrichment_id = "openfda_labels"

    def enrich(self, items: tuple[str, ...]) -> list[EnrichmentFinding]:
        from src.medical.knowledge.openfda_ports import label_interaction_evidence

        out: list[EnrichmentFinding] = []
        for item in items:
            for row in label_interaction_evidence(item):
                interactions = row.get("drug_interactions") or []
                boxed = row.get("boxed_warning") or []
                if interactions:
                    out.append(
                        EnrichmentFinding(
                            severity="info",
                            mechanism="enrichment:openfda:drug_interactions",
                            items=(item,),
                            message=(
                                "DRAFT — clinician review required: openFDA drug-interactions section "
                                f"for {item}"
                            ),
                            source_id="openfda",
                            source_version=str(row.get("source_version") or "openfda:label"),
                            evidence_pointer="https://open.fda.gov/apis/drug/label/",
                        )
                    )
                for note in boxed[:1]:
                    out.append(
                        EnrichmentFinding(
                            severity="info",
                            mechanism="enrichment:openfda:boxed_warning",
                            items=(item,),
                            message=f"DRAFT — clinician review required: openFDA boxed warning — {note[:160]}",
                            source_id="openfda",
                            source_version=str(row.get("source_version") or "openfda:label"),
                            evidence_pointer="https://open.fda.gov/apis/drug/label/",
                        )
                    )
        return out


class LiverToxLinkEnrichment:
    """LiverTox hepatotoxicity link-outs for hepatotoxic drug classes."""

    enrichment_id = "livertox"

    _HEPATO_ITEMS = frozenset({"simvastatin", "atorvastatin", "rosuvastatin"})

    def enrich(self, items: tuple[str, ...]) -> list[EnrichmentFinding]:
        out: list[EnrichmentFinding] = []
        for item in items:
            if item not in self._HEPATO_ITEMS:
                continue
            out.append(
                EnrichmentFinding(
                    severity="info",
                    mechanism="enrichment:livertox:hepatotoxicity",
                    items=(item,),
                    message=f"DRAFT — clinician review required: LiverTox profile for {item}",
                    source_id="livertox_nih",
                    source_version="linkout_v1",
                    evidence_pointer=f"https://www.ncbi.nlm.nih.gov/books/NBK547852/?term={item}",
                )
            )
        return out
