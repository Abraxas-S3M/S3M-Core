"""Curated synthetic patient mappings and deterministic dual-feed case fixtures."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from src.medical.evidence_twin.models import SourceResourceIdentity, VerifiedPatientMapping

# Demo tenants: identical source ids in different tenants must remain isolated.
TENANT_ALPHA = "tenant-alpha-synthetic"
TENANT_BETA = "tenant-beta-synthetic"

FEED_LAB_A = "feed-hospital-lab-a"
FEED_LAB_B = "feed-hospital-lab-b"

CASE_VERIFIED = "pet-case-verified-hba1c"
CASE_AMBIGUOUS = "pet-case-ambiguous-creatinine"

INTERNAL_PATIENT_VERIFIED = "urn:medx:internal:patient:verified-001"
INTERNAL_PATIENT_AMBIGUOUS = "urn:medx:internal:patient:ambiguous-002"

SHARED_EVENT_HBA1C = "urn:medx:synthetic:event:hba1c-2024-06-15-001"

MAPPING_VERSION = "curated_pet_mappings_v1"


def curated_patient_mappings() -> List[VerifiedPatientMapping]:
    """Curated MPI-style mappings used by synthetic feeds (no live interfaces)."""
    rows = [
        (TENANT_ALPHA, FEED_LAB_A, "PT-ALPHA-A-8841", INTERNAL_PATIENT_VERIFIED),
        (TENANT_ALPHA, FEED_LAB_B, "PT-ALPHA-B-3320", INTERNAL_PATIENT_VERIFIED),
        (TENANT_ALPHA, FEED_LAB_A, "PT-ALPHA-A-9012", INTERNAL_PATIENT_AMBIGUOUS),
        (TENANT_ALPHA, FEED_LAB_B, "PT-ALPHA-B-7788", INTERNAL_PATIENT_AMBIGUOUS),
        # Cross-tenant collision guard: same source id string, different tenant.
        (TENANT_BETA, FEED_LAB_A, "PT-ALPHA-A-8841", "urn:medx:internal:patient:beta-other"),
    ]
    out: List[VerifiedPatientMapping] = []
    for tenant, feed, src_pt, internal in rows:
        out.append(
            VerifiedPatientMapping(
                tenant_id=tenant,
                feed_id=feed,
                patient_source_id=src_pt,
                identifier_namespace="urn:medx:synthetic:mpi",
                internal_patient_id=internal,
                mapping_version=MAPPING_VERSION,
                verified=True,
                reason_code="curated_fixture",
            )
        )
    return out


def _obs_payload(
    *,
    loinc: str,
    display: str,
    value: float | None,
    unit: str,
    method: str | None = None,
    event_id: Dict[str, str] | None = None,
    internal_patient_id: str,
) -> Dict[str, Any]:
    return {
        "loinc": loinc,
        "display": display,
        "_internal_patient_id": internal_patient_id,
        "quantity": {
            "value": value,
            "unit": unit,
            "system": "http://unitsofmeasure.org",
            "method": method,
            "code": loinc,
        },
        "event_identifier": event_id,
    }


def feed_case_verified_hba1c() -> Tuple[List[SourceResourceIdentity], List[SourceResourceIdentity]]:
    """
    Two feeds for one patient: trustworthy shared event id → auto-confirm candidate.
    Includes contradictory trusted match and a later correction on feed B.
    """
    feed_a: List[SourceResourceIdentity] = [
        SourceResourceIdentity(
            tenant_id=TENANT_ALPHA,
            feed_id=FEED_LAB_A,
            source_resource_id="obs-hba1c-a-001",
            identifier_namespace="urn:ietf:rfc:4122",
            source_version="v1",
            patient_source_id="PT-ALPHA-A-8841",
            resource_type="Observation",
            occurred_at="2024-06-15T08:00:00Z",
            payload=_obs_payload(
                loinc="4548-4",
                display="Hemoglobin A1c",
                value=7.2,
                unit="%",
                event_id={"system": "urn:medx:synthetic:event", "value": SHARED_EVENT_HBA1C},
                internal_patient_id=INTERNAL_PATIENT_VERIFIED,
            ),
        ),
        # Contradictory values but still shared event id → review required.
        SourceResourceIdentity(
            tenant_id=TENANT_ALPHA,
            feed_id=FEED_LAB_A,
            source_resource_id="obs-hba1c-a-002",
            identifier_namespace="urn:ietf:rfc:4122",
            source_version="v1",
            patient_source_id="PT-ALPHA-A-8841",
            resource_type="Observation",
            occurred_at="2024-07-01T09:00:00Z",
            payload=_obs_payload(
                loinc="4548-4",
                display="Hemoglobin A1c",
                value=6.8,
                unit="%",
                event_id={
                    "system": "urn:medx:synthetic:event",
                    "value": "urn:medx:synthetic:event:hba1c-2024-07-01-contra",
                },
                internal_patient_id=INTERNAL_PATIENT_VERIFIED,
            ),
        ),
    ]
    feed_b: List[SourceResourceIdentity] = [
        SourceResourceIdentity(
            tenant_id=TENANT_ALPHA,
            feed_id=FEED_LAB_B,
            source_resource_id="obs-hba1c-b-001",
            identifier_namespace="urn:ietf:rfc:4122",
            source_version="v1",
            patient_source_id="PT-ALPHA-B-3320",
            resource_type="Observation",
            occurred_at="2024-06-15T08:05:00Z",
            payload=_obs_payload(
                loinc="4548-4",
                display="Hemoglobin A1c",
                value=7.2,
                unit="%",
                event_id={"system": "urn:medx:synthetic:event", "value": SHARED_EVENT_HBA1C},
                internal_patient_id=INTERNAL_PATIENT_VERIFIED,
            ),
        ),
        SourceResourceIdentity(
            tenant_id=TENANT_ALPHA,
            feed_id=FEED_LAB_B,
            source_resource_id="obs-hba1c-b-002",
            identifier_namespace="urn:ietf:rfc:4122",
            source_version="v1",
            patient_source_id="PT-ALPHA-B-3320",
            resource_type="Observation",
            occurred_at="2024-07-01T09:10:00Z",
            payload=_obs_payload(
                loinc="4548-4",
                display="Hemoglobin A1c",
                value=7.4,
                unit="%",
                event_id={
                    "system": "urn:medx:synthetic:event",
                    "value": "urn:medx:synthetic:event:hba1c-2024-07-01-contra",
                },
                internal_patient_id=INTERNAL_PATIENT_VERIFIED,
            ),
        ),
    ]
    return feed_a, feed_b


def feed_case_verified_hba1c_correction() -> SourceResourceIdentity:
    """Later amendment on feed B for the contradictory pair (version bump)."""
    return SourceResourceIdentity(
        tenant_id=TENANT_ALPHA,
        feed_id=FEED_LAB_B,
        source_resource_id="obs-hba1c-b-002",
        identifier_namespace="urn:ietf:rfc:4122",
        source_version="v2",
        patient_source_id="PT-ALPHA-B-3320",
        resource_type="Observation",
        occurred_at="2024-07-01T09:10:00Z",
        payload=_obs_payload(
            loinc="4548-4",
            display="Hemoglobin A1c",
            value=6.8,
            unit="%",
            event_id={
                "system": "urn:medx:synthetic:event",
                "value": "urn:medx:synthetic:event:hba1c-2024-07-01-contra",
            },
            internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        ),
    )


def feed_case_ambiguous_creatinine() -> Tuple[List[SourceResourceIdentity], List[SourceResourceIdentity]]:
    """Similar labs same day but no shared event identifier — human review only."""
    feed_a = [
        SourceResourceIdentity(
            tenant_id=TENANT_ALPHA,
            feed_id=FEED_LAB_A,
            source_resource_id="obs-creat-a-101",
            identifier_namespace="urn:ietf:rfc:4122",
            source_version="v1",
            patient_source_id="PT-ALPHA-A-9012",
            resource_type="Observation",
            occurred_at="2024-05-20T10:00:00Z",
            payload=_obs_payload(
                loinc="2160-0",
                display="Creatinine",
                value=1.1,
                unit="mg/dL",
                internal_patient_id=INTERNAL_PATIENT_AMBIGUOUS,
            ),
        ),
    ]
    feed_b = [
        SourceResourceIdentity(
            tenant_id=TENANT_ALPHA,
            feed_id=FEED_LAB_B,
            source_resource_id="obs-creat-b-202",
            identifier_namespace="urn:ietf:rfc:4122",
            source_version="v1",
            patient_source_id="PT-ALPHA-B-7788",
            resource_type="Observation",
            occurred_at="2024-05-20T10:00:00Z",
            payload=_obs_payload(
                loinc="2160-0",
                display="Creatinine",
                value=97.8,
                unit="umol/L",
                internal_patient_id=INTERNAL_PATIENT_AMBIGUOUS,
            ),
        ),
    ]
    return feed_a, feed_b


def feed_incompatible_units_pair() -> Tuple[SourceResourceIdentity, SourceResourceIdentity]:
    """Incompatible units without curated conversion rule."""
    left = SourceResourceIdentity(
        tenant_id=TENANT_ALPHA,
        feed_id=FEED_LAB_A,
        source_resource_id="obs-custom-a",
        identifier_namespace="urn:ietf:rfc:4122",
        source_version="v1",
        patient_source_id="PT-ALPHA-A-8841",
        resource_type="Observation",
        occurred_at="2024-08-01T00:00:00Z",
        payload=_obs_payload(
            loinc="99999-0",
            display="Synthetic custom analyte",
            value=5.0,
            unit="arb",
            event_id={
                "system": "urn:medx:synthetic:event",
                "value": "urn:medx:synthetic:event:custom-incompat",
            },
            internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        ),
    )
    right = SourceResourceIdentity(
        tenant_id=TENANT_ALPHA,
        feed_id=FEED_LAB_B,
        source_resource_id="obs-custom-b",
        identifier_namespace="urn:ietf:rfc:4122",
        source_version="v1",
        patient_source_id="PT-ALPHA-B-3320",
        resource_type="Observation",
        occurred_at="2024-08-01T00:00:00Z",
        payload=_obs_payload(
            loinc="99999-0",
            display="Synthetic custom analyte",
            value=5.0,
            unit="index",
            event_id={
                "system": "urn:medx:synthetic:event",
                "value": "urn:medx:synthetic:event:custom-incompat",
            },
            internal_patient_id=INTERNAL_PATIENT_VERIFIED,
        ),
    )
    return left, right


def tenant_collision_resource() -> SourceResourceIdentity:
    """Identical source resource id in tenant beta — must not link to tenant alpha."""
    return SourceResourceIdentity(
        tenant_id=TENANT_BETA,
        feed_id=FEED_LAB_A,
        source_resource_id="obs-hba1c-a-001",
        identifier_namespace="urn:ietf:rfc:4122",
        source_version="v1",
        patient_source_id="PT-ALPHA-A-8841",
        resource_type="Observation",
        occurred_at="2024-06-15T08:00:00Z",
        payload=_obs_payload(
            loinc="4548-4",
            display="Hemoglobin A1c",
            value=9.9,
            unit="%",
            event_id={"system": "urn:medx:synthetic:event", "value": SHARED_EVENT_HBA1C},
            internal_patient_id="urn:medx:internal:patient:beta-other",
        ),
    )