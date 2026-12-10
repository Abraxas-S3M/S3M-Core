"""Load versioned care-episode referral fixture policy."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

_DEFAULT = (
    Path(__file__).resolve().parents[4] / "configs" / "medical" / "medx_care_episode_referral_v1.yaml"
)


@dataclass(frozen=True)
class ReferralFixtureScope:
    episode_id: str
    case_id: str
    patient_id: str
    finding_id: str
    sending_team_actor: str
    sending_owner_id: str
    receiving_team_actor: str
    receiving_owner_id: str
    destination_id: str


@dataclass(frozen=True)
class CareEpisodeReferralPolicy:
    policy_id: str
    policy_version: int
    revision: str
    fixture_scope: ReferralFixtureScope
    authorized_recipient_roles: Tuple[str, ...]
    incumbent_accountable_until_accepted: bool
    receiver_resolvable_namespaces: Tuple[str, ...]
    sender_resolvable_namespaces: Tuple[str, ...]
    raw: Dict[str, Any]

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "CareEpisodeReferralPolicy":
        policy_path = path or _DEFAULT
        with open(policy_path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        if not isinstance(raw, dict):
            raise ValueError("referral policy must be a mapping")
        scope_raw = raw.get("fixture_scope") or {}
        transfer = raw.get("transfer") or {}
        preview = raw.get("preview") or {}
        scope = ReferralFixtureScope(
            episode_id=str(scope_raw["episode_id"]),
            case_id=str(scope_raw["case_id"]),
            patient_id=str(scope_raw["patient_id"]),
            finding_id=str(scope_raw["finding_id"]),
            sending_team_actor=str(scope_raw["sending_team_actor"]),
            sending_owner_id=str(scope_raw["sending_owner_id"]),
            receiving_team_actor=str(scope_raw["receiving_team_actor"]),
            receiving_owner_id=str(scope_raw["receiving_owner_id"]),
            destination_id=str(scope_raw["destination_id"]),
        )
        roles = transfer.get("authorized_recipient_roles") or []
        recv_ns = preview.get("receiver_resolvable_source_namespaces") or []
        send_ns = preview.get("sender_resolvable_source_namespaces") or []
        return cls(
            policy_id=str(raw.get("policy_id", "")),
            policy_version=int(raw.get("policy_version", 0)),
            revision=str(raw.get("revision", "")),
            fixture_scope=scope,
            authorized_recipient_roles=tuple(str(r) for r in roles),
            incumbent_accountable_until_accepted=bool(
                transfer.get("incumbent_accountable_until_accepted", True)
            ),
            receiver_resolvable_namespaces=tuple(str(n) for n in recv_ns),
            sender_resolvable_namespaces=tuple(str(n) for n in send_ns),
            raw=raw,
        )

    def assert_fixture_actor(self, actor_id: str, *, role: str) -> None:
        scope = self.fixture_scope
        if role == "sending":
            if actor_id not in {scope.sending_team_actor, scope.sending_owner_id}:
                raise ValueError("sending_actor_out_of_scope")
        elif role == "receiving":
            if actor_id not in {scope.receiving_team_actor, scope.receiving_owner_id}:
                raise ValueError("receiving_actor_out_of_scope")
        else:
            raise ValueError(f"unknown role {role}")

    def team_for_actor(self, actor_id: str) -> str:
        scope = self.fixture_scope
        if actor_id in {scope.sending_team_actor, scope.sending_owner_id}:
            return scope.sending_team_actor
        if actor_id in {scope.receiving_team_actor, scope.receiving_owner_id}:
            return scope.receiving_team_actor
        return actor_id