"""FHIR-style code system URIs for MEDX terminology crosswalks."""

from __future__ import annotations

from enum import StrEnum


class TerminologySystem(StrEnum):
    """Engine-facing vocabulary identifiers (URI or short alias)."""

    MESH = "http://id.nlm.nih.gov/mesh"
    ICD11 = "http://id.who.int/icd/entity"
    ICD10CM = "http://hl7.org/fhir/sid/icd-10-cm"
    LOINC = "http://loinc.org"
    UMLS = "http://www.nlm.nih.gov/research/umls"
    HPO = "http://purl.obolibrary.org/obo/hp"
    RXNORM = "http://www.nlm.nih.gov/research/umls/rxnorm"


_ALIASES: dict[str, TerminologySystem] = {
    "mesh": TerminologySystem.MESH,
    "icd11": TerminologySystem.ICD11,
    "icd-11": TerminologySystem.ICD11,
    "icd10cm": TerminologySystem.ICD10CM,
    "icd-10-cm": TerminologySystem.ICD10CM,
    "loinc": TerminologySystem.LOINC,
    "umls": TerminologySystem.UMLS,
    "hpo": TerminologySystem.HPO,
    "rxnorm": TerminologySystem.RXNORM,
}


def normalize_system(system: str) -> TerminologySystem:
    token = (system or "").strip()
    if not token:
        raise ValueError("system is required")
    lowered = token.lower().rstrip("/")
    if lowered in _ALIASES:
        return _ALIASES[lowered]
    for member in TerminologySystem:
        if member.value.lower() == lowered or member.value.lower().rstrip("/") == lowered:
            return member
    raise KeyError(f"unknown terminology system: {system!r}")


def system_uri(system: TerminologySystem) -> str:
    return system.value
