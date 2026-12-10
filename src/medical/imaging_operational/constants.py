"""Synthetic imaging service-line operational scorecard labels — not research or silent pilot."""

from __future__ import annotations

from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]

SYNTHETIC_OPERATIONAL_LABEL = "SYNTHETIC_MEDX_IMAGING_OPERATIONAL_SCORECARD"
SERVICE_LINE_ID = "synthetic_imaging_follow_up_v1"
METRIC_FAMILY = "care_team_operational"
PROMPT_PROVENANCE = "recorded_episodes_prompt_52_55_v1"

POLICY_PATH = _REPO / "configs/medical/medx_imaging_operational_scorecard_policy_v1.yaml"
RECORDED_EPISODES_FIXTURE = (
    _REPO / "fixtures/medical/imaging_operational/recorded_episodes_prompt_52_55_v1.json"
)