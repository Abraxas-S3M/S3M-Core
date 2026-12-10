"""Load versioned synthetic follow-up policy fixtures."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

_DEFAULT_POLICY = Path(__file__).resolve().parents[3] / "configs" / "medical" / "follow_up_policy_v1.yaml"


@dataclass(frozen=True)
class FollowUpPolicy:
    policy_id: str
    policy_version: int
    revision: str
    default_due_hours: int
    eligible_result_kinds: tuple[str, ...]
    authorized_recipient_roles: tuple[str, ...]
    reopen_on_finding_amendment: bool
    reopen_on_result_correction: bool
    reopen_on_result_withdrawal: bool
    retain_prior_closure_evidence: bool
    incumbent_accountable_until_accepted: bool
    raw: Dict[str, Any]

    @classmethod
    def from_mapping(cls, raw: Dict[str, Any]) -> "FollowUpPolicy":
        """Parse follow-up policy from an in-memory YAML mapping (site policy release drafts)."""
        if not isinstance(raw, dict):
            raise ValueError("follow-up policy fixture must be a mapping")
        timing = raw.get("timing") or {}
        closure = raw.get("closure") or {}
        reopen = raw.get("reopen") or {}
        transfer = raw.get("transfer") or {}
        kinds = closure.get("eligible_result_kinds") or []
        roles = transfer.get("authorized_recipient_roles") or []
        return cls(
            policy_id=str(raw.get("policy_id", "")),
            policy_version=int(raw.get("policy_version", 0)),
            revision=str(raw.get("revision", "")),
            default_due_hours=int(timing.get("default_due_hours", 72)),
            eligible_result_kinds=tuple(str(k) for k in kinds),
            authorized_recipient_roles=tuple(str(r) for r in roles),
            reopen_on_finding_amendment=bool(reopen.get("on_finding_amendment", True)),
            reopen_on_result_correction=bool(reopen.get("on_result_correction", True)),
            reopen_on_result_withdrawal=bool(reopen.get("on_result_withdrawal", True)),
            retain_prior_closure_evidence=bool(reopen.get("retain_prior_closure_evidence", True)),
            incumbent_accountable_until_accepted=bool(transfer.get("incumbent_accountable_until_accepted", True)),
            raw=dict(raw),
        )

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "FollowUpPolicy":
        policy_path = path or _DEFAULT_POLICY
        with open(policy_path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        if not isinstance(raw, dict):
            raise ValueError("follow-up policy fixture must be a mapping")
        return cls.from_mapping(raw)