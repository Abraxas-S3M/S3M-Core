"""Specialist forecast policy — fail closed when configuration or inputs are incomplete."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import yaml

from src.medical.forecast.constants import (
    DEFAULT_POLICY_VERSION,
    DEFAULT_PRODUCER_ID,
    DEFAULT_PRODUCER_VERSION,
    FIXED_HORIZON_DAYS,
    SYNTHETIC_FORECAST_TARGET,
)
from src.medical.forecast.models import InputCoverage


@dataclass(frozen=True)
class ForecastPolicy:
    """Bounded issuance rules for synthetic MEDX forecasts."""

    policy_version: str
    allowed_targets: Set[str]
    allowed_producer_ids: Set[str]
    min_observation_count: int
    fixed_horizon_days: int
    abstain_on_unresolved_chain: bool

    def validate_issuance(
        self,
        *,
        forecast_target: str,
        horizon_days: int,
        producer_id: str,
        coverage: InputCoverage,
        chain_unresolved: bool,
    ) -> Optional[str]:
        if forecast_target not in self.allowed_targets:
            return f"target {forecast_target!r} not allowed by policy {self.policy_version}"
        if horizon_days != self.fixed_horizon_days:
            return f"horizon {horizon_days} must equal policy fixed horizon {self.fixed_horizon_days}"
        if producer_id not in self.allowed_producer_ids:
            return f"producer {producer_id!r} not authorized"
        if coverage.observation_count < self.min_observation_count:
            return "insufficient observation coverage for issuance"
        if self.abstain_on_unresolved_chain and chain_unresolved:
            return "unresolved evidence chain at checkpoint"
        return None


def _default_policy() -> ForecastPolicy:
    return ForecastPolicy(
        policy_version=DEFAULT_POLICY_VERSION,
        allowed_targets={SYNTHETIC_FORECAST_TARGET},
        allowed_producer_ids={DEFAULT_PRODUCER_ID},
        min_observation_count=1,
        fixed_horizon_days=FIXED_HORIZON_DAYS,
        abstain_on_unresolved_chain=True,
    )


def load_forecast_policy(path: Optional[Path] = None) -> ForecastPolicy:
    """Load YAML policy; missing file in production mode should fail closed for callers that require it."""
    cfg_path = path or Path(
        (os.environ.get("S3M_MEDX_FORECAST_POLICY") or "configs/medical/forecast_policy_v1.yaml").strip()
    )
    if not cfg_path.is_file():
        return _default_policy()
    raw: Dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    return ForecastPolicy(
        policy_version=str(raw.get("policy_version") or DEFAULT_POLICY_VERSION),
        allowed_targets=set(raw.get("allowed_targets") or [SYNTHETIC_FORECAST_TARGET]),
        allowed_producer_ids=set(raw.get("allowed_producer_ids") or [DEFAULT_PRODUCER_ID]),
        min_observation_count=int(raw.get("min_observation_count") or 1),
        fixed_horizon_days=int(raw.get("fixed_horizon_days") or FIXED_HORIZON_DAYS),
        abstain_on_unresolved_chain=bool(raw.get("abstain_on_unresolved_chain", True)),
    )


def default_producer_version() -> str:
    return DEFAULT_PRODUCER_VERSION