"""Site policy capability domains — map to existing MEDX YAML fixtures and validators."""

from __future__ import annotations

from enum import StrEnum


class SitePolicyCapability(StrEnum):
    """Each capability reuses an existing configuration format and validator."""

    FHIR_CONFORMANCE = "fhir_conformance"
    ACCESS_LIFECYCLE = "access_lifecycle"
    TERMINOLOGY = "terminology"
    COVERAGE = "coverage"
    REFERRAL = "referral"
    EXPORT = "export"


ALL_SITE_POLICY_CAPABILITIES = frozenset(SitePolicyCapability)


def normalize_capability(value: object) -> SitePolicyCapability:
    token = str(value or "").strip().lower()
    for cap in SitePolicyCapability:
        if cap.value == token or cap.name.lower() == token:
            return cap
    raise ValueError(f"unknown site policy capability: {value!r}")