"""Version pins for molecular hypothesis lab — research plane only, never care automation."""

from __future__ import annotations

MODULE_VERSION = "medx.research_lab.v1"
MANIFEST_SCHEMA_VERSION = "medx.research_lab.run_manifest.v1"
EXPERIMENT_SCHEMA_VERSION = "medx.research_lab.experiment_spec.v1"

OUTPUT_CLASSIFICATION = "research_molecular_hypothesis"
DRAFT_NOTICE = "DRAFT — clinician review required"
SYNTHETIC_LABEL = "synthetic_non_identifying"

# Isolated job runner contract — no PHI payloads, no outbound network in production profile.
DEFAULT_ISOLATION_PROFILE = "gvisor-operator"
DEFAULT_NETWORK_POLICY = "egress_deny_all"

MODEL_CELLGEMMA = "cellgemma_e4b"
MODEL_SCGPT = "scgpt"
MODEL_BOLTZ = "boltz"

PROMOTION_RECORD_SCHEMA = "medx.research_lab.validated_study_record.v1"
