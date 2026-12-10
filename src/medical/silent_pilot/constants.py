"""Stable labels for MEDX silent pilot engineering evidence."""

from __future__ import annotations

from pathlib import Path

SYNTHETIC_ENGINEERING_LABEL = "SYNTHETIC_MEDX_ENGINEERING_EVIDENCE"
HARNESS_VERSION = "medx.imaging_followup.silent_pilot.harness.v1"
BASELINE_ENGINE = "deterministic_baseline_v1"
SHADOW_ENGINE = "engineering_shadow_candidate_v1"

_REPO = Path(__file__).resolve().parents[3]
PROTOCOL_PATH = _REPO / "configs/medical/medx_imaging_followup_silent_pilot_protocol_v1.yaml"
CASES_FIXTURE_PATH = _REPO / "fixtures/medical/silent_pilot/cases_v1.json"

# Shadow artifacts must never be written to live workflow stores.
ENGINEERING_OUTPUT_SURFACE = "silent_pilot_engineering_report"