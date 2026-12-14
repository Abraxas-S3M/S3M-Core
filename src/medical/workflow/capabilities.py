"""MEDX workflow capability labels — hospital RBAC separate from request-body role strings."""

from __future__ import annotations

from enum import StrEnum


class MedxCapability(StrEnum):
    READ = "medx:read"
    REVIEW = "medx:review"
    ASSIGNMENT = "medx:assignment"
    IMPORT = "medx:import"
    PATIENT_CONTRIBUTE = "medx:patient-contribute"
    PATIENT_RESPOND = "medx:patient_respond"
    GENOMIC_REVIEW = "medx:genomic_review"
    OPERATIONAL_METRICS = "medx:operational_metrics"
    POLICY_ADMIN = "medx:policy_admin"
    SCHEDULING_ADMIN = "medx:scheduling_admin"
    AUDIT_READ = "medx:audit_read"
    COMPLIANCE = "medx:compliance"
    PATIENT_READ = "medx:patient_read"


ALL_CAPABILITIES = frozenset(MedxCapability)


def normalize_capabilities(values: object) -> frozenset[MedxCapability]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        return frozenset()
    out: set[MedxCapability] = set()
    for raw in values:
        token = str(raw).strip().lower()
        for cap in MedxCapability:
            if cap.value == token or cap.name.lower() == token:
                out.add(cap)
                break
    return frozenset(out)