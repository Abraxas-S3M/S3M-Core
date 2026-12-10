"""Identifiers and prompt mapping for hospital acceptance rehearsal."""

from __future__ import annotations

from pathlib import Path

HOSPITAL_ACCEPTANCE_LABEL = "SYNTHETIC_MEDX_HOSPITAL_INTEGRATION_REHEARSAL"
ACCEPTANCE_RECORD_SCHEMA = "medx.hospital_acceptance_record.v1"
HANDOFF_SCHEMA = "medx.clinician_handoff.v1"
EXPORT_SCHEMA = "medx.clinician_export.v1"
SILENT_PILOT_SCHEMA = "medx.silent_pilot_adjudication.v1"

# Recorded at acceptance build time via git; pinned name for operator diff queries.
MEDX_ACCEPTANCE_BASELINE_REF = "a5bda04612fe31a4fdc89942a59ac8ff81b599a7"

_FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "hospital_acceptance"
SITE_ALPHA_CONTRACT = _FIXTURES / "site_alpha_contract_v1.yaml"
SITE_BETA_CONTRACT = _FIXTURES / "site_beta_contract_v1.yaml"

PROMPT_SCOPE: dict[int, str] = {
    41: "Two synthetic hospital profiles with versioned site contracts and conformance checks",
    42: "Authorized patient binding per site with identical upstream MPI identifiers",
    43: "Simulated EHR launch from sending site in the contract-required encounter",
    44: "Authoritative PET workflow: original import, review, close obligation, amendment, reopen, checkpoint replay",
    45: "Clinician-authored handoff to simulated receiver with approval, receipt, and safe retry",
    46: "Scoped clinician-reviewed export surface with grant enforcement",
    47: "Revoked source grant probes on current detail, historical replay, and export",
    48: "Operator pause and restore of handoff processing mid-import",
    49: "Silent-pilot independent adjudication and aggregate rehearsal metrics",
    50: "Versioned acceptance record, runbook, scope diff guard, and hospital partner decision register",
}