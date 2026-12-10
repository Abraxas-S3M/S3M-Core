"""Stable identifiers and prompt mapping for the MEDX pilot rehearsal."""

from __future__ import annotations

from pathlib import Path

PILOT_SYNTHETIC_LABEL = "SYNTHETIC_MEDX_PILOT_REHEARSAL"
PILOT_DB_DIR_ENV = "S3M_MEDX_PILOT_DB_DIR"
DEFAULT_PILOT_DB_DIR = "data/medx_pilot_rehearsal"

_FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "pilot"

PATIENT_COMPANION_SEED = _FIXTURES / "patient_companion_seed.json"
GENOMIC_V1 = _FIXTURES / "genomic_variant_v1.json"
GENOMIC_V2 = _FIXTURES / "genomic_variant_v2_curator_release.json"
RESEARCH_ALPHA = _FIXTURES / "research_aggregate_site_alpha.json"
RESEARCH_BETA = _FIXTURES / "research_aggregate_site_beta.json"

# Prompt coverage map (engineering staging — not clinical validation).
PROMPT_SCOPE: dict[int, str] = {
    21: "Isolated synthetic store layout, launch, reset, and checkpoint replay hooks",
    22: "Clinician track: demo06 import, specialist evidence review, amendment, obligation reopen, prior review reconstruction",
    23: "Patient companion: update request, captured response, clinician review, follow-up state",
    24: "Research track: two-site approved aggregates, suppression/coverage, reproducibility digest",
    25: "Genetics track: curator release triggers mandatory new genetics review",
    26: "Operational resilience: duplicate delivery, restart, migration recovery, interrupted sync, stale review, revoked grants, site isolation",
    27: "Measured readiness scorecard artifact",
    28: "Reviewer walkthrough documentation",
    29: "Hospital pilot gap register tied to evidence",
    30: "Batch rehearsal handoff: demo06 dependency map, baseline verification gate for Prompts 31–50",
    31: "Imaging follow-up silent pilot protocol, adjudication seals, and shadow engineering eval",
    32: "Reproducible offline staging release manifest, preflight, install/upgrade, backup/restore",
}