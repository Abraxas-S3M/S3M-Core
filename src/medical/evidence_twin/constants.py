"""PET reconciliation constants — version pins for deterministic synthetic evaluation."""

from __future__ import annotations

MATCHING_RULE_VERSION = "pet_match_rules_v1"
CONVERSION_RULE_VERSION = "pet_unit_conversion_v1"

# Reason codes stored on proposals and reviewer decisions (audit trail).
REASON_SHARED_EVENT_IDENTIFIER = "shared_event_identifier"
REASON_SIMILARITY_ONLY = "similarity_insufficient_identity"
REASON_CONTRADICTORY_VALUES = "contradictory_measurement_values"
REASON_SOURCE_AMENDMENT = "source_amendment_requires_re_review"
REASON_REVIEWER_CONFIRMED = "reviewer_confirmed"
REASON_REVIEWER_REJECTED = "reviewer_rejected"
REASON_REVIEWER_REVERSED = "reviewer_reversed"
REASON_DUPLICATE_BOUND = "duplicate_proposal_bound"
REASON_CROSS_TENANT_ID_COLLISION = "cross_tenant_identifier_isolation"