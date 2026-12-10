"""Synthetic identity binding scenarios — two-site id reuse, dual identities, source corrections."""

from __future__ import annotations

from typing import Any, Dict

SYNTHETIC_TENANT = "tenant-medx-identity-synth"

SITE_A_AUTHORITY = "urn:medx:synthetic:site:hospital-a"
SITE_B_AUTHORITY = "urn:medx:synthetic:site:hospital-b"
SITE_A_NAMESPACE = "urn:medx:intake:adapter-hospital-a"
SITE_B_NAMESPACE = "urn:medx:intake:adapter-hospital-b"

# Same MRN string at two sites — different assigning authority → distinct patients.
SHARED_MRN = "MRN-8842001"

INTERNAL_PATIENT_ALICE = "urn:medx:internal:patient:alice-001"
INTERNAL_PATIENT_BOB = "urn:medx:internal:patient:bob-002"

# One patient, two source identities (feeds A and B).
ALICE_SOURCE_A = "PT-SITE-A-ALICE"
ALICE_SOURCE_B = "PT-SITE-B-ALICE"

CASE_CROSS_SITE_REUSE = "identity-case-cross-site-mrn-reuse"
CASE_DUAL_SOURCE_ONE_PATIENT = "identity-case-dual-source-identities"
CASE_SOURCE_CORRECTION = "identity-case-source-correction"


def _hash_label(name: str) -> str:
    import hashlib

    return hashlib.sha256(name.encode()).hexdigest()[:16]


def evidence_for(name_given: str, name_family: str, *, birth_date: str = "1972-04-10") -> Dict[str, Any]:
    return {
        "given_name_hash": _hash_label(name_given),
        "family_name_hash": _hash_label(name_family),
        "birth_date": birth_date,
        "sex": "female",
    }


def site_a_key(mrn: str = SHARED_MRN) -> Dict[str, str]:
    return {
        "tenant_id": SYNTHETIC_TENANT,
        "assigning_authority": SITE_A_AUTHORITY,
        "source_namespace": SITE_A_NAMESPACE,
        "source_identifier": mrn,
    }


def site_b_key(mrn: str = SHARED_MRN) -> Dict[str, str]:
    return {
        "tenant_id": SYNTHETIC_TENANT,
        "assigning_authority": SITE_B_AUTHORITY,
        "source_namespace": SITE_B_NAMESPACE,
        "source_identifier": mrn,
    }


def alice_feed_a_key() -> Dict[str, str]:
    return {
        "tenant_id": SYNTHETIC_TENANT,
        "assigning_authority": SITE_A_AUTHORITY,
        "source_namespace": SITE_A_NAMESPACE,
        "source_identifier": ALICE_SOURCE_A,
    }


def alice_feed_b_key() -> Dict[str, str]:
    return {
        "tenant_id": SYNTHETIC_TENANT,
        "assigning_authority": SITE_B_AUTHORITY,
        "source_namespace": SITE_B_NAMESPACE,
        "source_identifier": ALICE_SOURCE_B,
    }