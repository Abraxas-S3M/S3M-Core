"""Stable identifiers for MEDX service-line pilot rehearsal (Prompts 51–59)."""

from __future__ import annotations

from pathlib import Path

SERVICE_LINE_LABEL = "SYNTHETIC_MEDX_SERVICE_LINE_PILOT_REHEARSAL"
RELEASE_RECORD_SCHEMA = "medx.service_line_release_record.v1"
SCENARIO_CONNECTED = "service-line-connected"

# Baseline on main immediately before prompts 51–59 land (hospital acceptance 41–50).
MEDX_SERVICE_LINE_BASELINE_REF = "a5bda046"

_FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "service_line_pilot"
OFFLINE_RELEASE_MANIFEST = _FIXTURES / "offline_release_manifest_v1.json"

PROMPT_SCOPE: dict[int, str] = {
    51: "Offline release package verification with two isolated synthetic site profiles",
    52: "Connected scenario: simulated EHR launch, episode open, cited report review, amendment reopen",
    53: "Referral to receiving team, shift coverage handoff, and checkpoint reconstruction",
    54: "Patient companion response capture (English or Arabic) and close with reviewed evidence",
    55: "Interrupted import recovery without duplicate obligations, referrals, or messages",
    56: "Two-site isolation check and grant-revocation denial surfaces",
    57: "Operational scorecard from persisted events linked to simulation inputs",
    58: "Browser acceptance smoke and package verification capture",
    59: "Versioned service-line release record, runbook, reset/verify commands, scope guard",
}