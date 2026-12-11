"""Contract tests for licensed interaction sources (MX-16)."""

from __future__ import annotations

from pathlib import Path

from src.medical.precision.interaction_service import InteractionScreeningService, normalize_knowledge
from src.medical.precision.interaction_sources import (
    LicensedInteractionSource,
    LiverToxLinkEnrichment,
    NihOdsDslEnrichment,
    RecordedLicensedInteractionSource,
)


def test_recorded_licensed_source_satisfies_protocol() -> None:
    src = RecordedLicensedInteractionSource()
    assert isinstance(src, LicensedInteractionSource)
    bundle = src.load()
    assert bundle.source_id
    assert bundle.source_version
    assert bundle.evidence_pointer
    assert "simvastatin" in bundle.knowledge


def test_normalize_knowledge_converts_list_fields_to_sets() -> None:
    raw = {"warfarin": {"pd": ["bleeding"], "food_sensitive": ["vitamin_k"]}}
    norm = normalize_knowledge(raw)
    assert norm["warfarin"]["pd"] == {"bleeding"}


def test_every_service_finding_has_provenance() -> None:
    svc = InteractionScreeningService()
    rep = svc.screen(["st_johns_wort", "simvastatin", "mystery_herb"])
    assert rep.findings
    for f in rep.findings:
        assert f.source_id, f"missing source_id on {f.mechanism}"
        assert f.source_version, f"missing source_version on {f.mechanism}"
        assert f.evidence_pointer, f"missing evidence_pointer on {f.mechanism}"


def test_open_enrichments_emit_provenance_for_eligible_items() -> None:
    ods = NihOdsDslEnrichment()
    liver = LiverToxLinkEnrichment()
    ods_hits = ods.enrich(("ginkgo", "metformin"))
    liver_hits = liver.enrich(("simvastatin", "metformin"))
    assert len(ods_hits) == 1
    assert len(liver_hits) == 1
    for ef in ods_hits + liver_hits:
        assert ef.source_id and ef.source_version and ef.evidence_pointer


def test_recorded_fixture_path_exists() -> None:
    path = Path(__file__).resolve().parents[3] / "fixtures/medical/interactions/licensed_interaction_recorded.json"
    assert path.is_file()
