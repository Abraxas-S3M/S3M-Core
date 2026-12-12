"""MX-48 terminology lookup, search, translate, licence gates."""

from __future__ import annotations

import pytest

from src.medical.terminology.registry import build_terminology_connectors
from src.medical.terminology.service import TerminologyService
from src.medical.terminology.source_config import (
    load_deployment_config,
    load_terminology_source_fragments,
    source_is_operable,
)
from src.medical.terminology.systems import TerminologySystem


@pytest.mark.parametrize(
    "system,query,code,display_substr",
    [
        (TerminologySystem.MESH, "diabetes", "D003920", "Diabetes"),
        (TerminologySystem.ICD11, "diabetes", "45537004", "diabetes"),
        (TerminologySystem.HPO, "polyuria", "HP:0000103", "Polyuria"),
        (TerminologySystem.RXNORM, "aspirin", "12345", "aspirin"),
    ],
)
def test_search_and_lookup_per_system(
    terminology_service: TerminologyService,
    system: TerminologySystem,
    query: str,
    code: str,
    display_substr: str,
) -> None:
    hits = terminology_service.search(system.value, query)
    assert hits, f"expected search hits for {system}"
    lookup = terminology_service.lookup(system.value, code)
    assert lookup is not None
    assert display_substr.lower() in lookup.display.lower()


def test_translate_icd10cm_to_icd11(terminology_service: TerminologyService) -> None:
    result = terminology_service.translate(
        "E11.9",
        TerminologySystem.ICD10CM.value,
        TerminologySystem.ICD11.value,
    )
    assert result.targets
    assert result.targets[0].code == "45537004"


def test_translate_hpo_to_mesh(terminology_service: TerminologyService) -> None:
    result = terminology_service.translate(
        "HP:0000103",
        TerminologySystem.HPO.value,
        TerminologySystem.MESH.value,
    )
    assert result.targets[0].code == "D014555"


def test_offline_staleness_report(terminology_service: TerminologyService, monkeypatch) -> None:
    monkeypatch.delenv("S3M_MEDX_KNOWLEDGE_LIVE", raising=False)
    status = terminology_service.status()
    assert status.offline_mode is True
    mesh = next(s for s in status.systems if s.system == TerminologySystem.MESH.value)
    assert mesh.stale is True
    assert mesh.fixture_only is True


def test_umls_and_loinc_licence_gate() -> None:
    fragments = load_terminology_source_fragments()
    deployment = load_deployment_config()
    assert source_is_operable(fragments["umls"], deployment=deployment) is False
    assert source_is_operable(fragments["loinc"], deployment=deployment) is False
    assert "umls" not in build_terminology_connectors(fragments=fragments)
