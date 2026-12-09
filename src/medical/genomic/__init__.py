"""MEDX synthetic germline laboratory evidence — recording and review only (no upstream genomics APIs)."""

from src.medical.genomic.authz import GENOMIC_REVIEW_PURPOSE, assert_genomic_review_access
from src.medical.genomic.models import FIXTURE_FORMAT_VERSION
from src.medical.genomic.service import GenomicEvidenceService, get_genomic_evidence_service

__all__ = [
    "FIXTURE_FORMAT_VERSION",
    "GENOMIC_REVIEW_PURPOSE",
    "GenomicEvidenceService",
    "assert_genomic_review_access",
    "get_genomic_evidence_service",
]