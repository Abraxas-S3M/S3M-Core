"""Versioned genomic reinterpretation comparison policy."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

_DEFAULT_POLICY = (
    Path(__file__).resolve().parents[3] / "configs" / "medical" / "genomics_reinterpretation_policy_v1.yaml"
)


class WatchOutcomeKind(str, Enum):
    CLASSIFICATION_CHANGE = "classification_change"
    SOURCE_WITHDRAWAL = "source_withdrawal"
    CONFLICTING_ASSERTION = "conflicting_assertion"
    UNCHANGED_REISSUE = "unchanged_reissue"
    AMBIGUOUS_MAPPING = "ambiguous_mapping"
    NO_ASSERTION_FOR_VARIANT = "no_assertion_for_variant"


@dataclass(frozen=True)
class ComparisonRule:
    kind: WatchOutcomeKind
    rule_id: str
    creates_review_item: bool
    assert_patient_impact: bool = True


@dataclass(frozen=True)
class GenomicsComparisonPolicy:
    policy_id: str
    policy_version: int
    revision: str
    rules: Dict[WatchOutcomeKind, ComparisonRule]
    dedup_fields: tuple[str, ...]
    follow_up_owner_actor_id: str
    obligation_prefix: str
    raw: Dict[str, Any]

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "GenomicsComparisonPolicy":
        policy_path = path or _DEFAULT_POLICY
        with open(policy_path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        if not isinstance(raw, dict):
            raise ValueError("genomics comparison policy must be a mapping")
        rules_raw = raw.get("comparison_rules") or {}
        rules: Dict[WatchOutcomeKind, ComparisonRule] = {}
        for key, body in rules_raw.items():
            kind = WatchOutcomeKind(str(key))
            rules[kind] = ComparisonRule(
                kind=kind,
                rule_id=str((body or {}).get("rule_id") or f"rule.{key}"),
                creates_review_item=bool((body or {}).get("creates_review_item", False)),
                assert_patient_impact=bool((body or {}).get("assert_patient_impact", True)),
            )
        dedup = tuple(str(f) for f in ((raw.get("deduplication") or {}).get("identity_fields") or []))
        follow = raw.get("follow_up") or {}
        return cls(
            policy_id=str(raw.get("policy_id", "")),
            policy_version=int(raw.get("policy_version", 0)),
            revision=str(raw.get("revision", "")),
            rules=rules,
            dedup_fields=dedup,
            follow_up_owner_actor_id=str(follow.get("owner_actor_id") or "care-team-genetics"),
            obligation_prefix=str(follow.get("obligation_prefix") or "genomics-reinterpret"),
            raw=raw,
        )

    def rule_for(self, kind: WatchOutcomeKind) -> ComparisonRule:
        rule = self.rules.get(kind)
        if rule is None:
            return ComparisonRule(
                kind=kind,
                rule_id=f"rule.{kind.value}",
                creates_review_item=False,
                assert_patient_impact=False,
            )
        return rule