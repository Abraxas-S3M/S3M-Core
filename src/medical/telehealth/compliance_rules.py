"""Effective-dated telehealth compliance rule engine."""

from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from src.medical.telehealth.models import ComplianceOutcome, ComplianceRuleResult, VisitType

_RULES_PATH = Path("configs/medical/telehealth_rules.yaml")


def _parse_day(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


@lru_cache(maxsize=1)
def load_rule_sets(path: Optional[str] = None) -> List[Dict[str, Any]]:
    p = Path(path or _RULES_PATH)
    if not p.is_file():
        return []
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    sets = data.get("rule_sets") or []
    return sets if isinstance(sets, list) else []


def clear_rules_cache() -> None:
    load_rule_sets.cache_clear()


def _active_sets(evaluation_day: date, jurisdiction: str) -> List[Dict[str, Any]]:
    active: List[Dict[str, Any]] = []
    for rs in load_rule_sets():
        if str(rs.get("jurisdiction") or "").upper() != jurisdiction.upper():
            continue
        start = _parse_day(str(rs["effective_from"]))
        end_raw = rs.get("effective_to")
        end = _parse_day(str(end_raw)) if end_raw else None
        if evaluation_day < start:
            continue
        if end is not None and evaluation_day > end:
            continue
        active.append(rs)
    return active


def evaluate_compliance(
    *,
    evaluation_date: str,
    jurisdiction: str = "US",
    visit_type: VisitType,
    context: Dict[str, Any],
) -> List[ComplianceRuleResult]:
    """Evaluate all rules active on evaluation_date for jurisdiction."""
    day = _parse_day(evaluation_date[:10])
    results: List[ComplianceRuleResult] = []
    for rule_set in _active_sets(day, jurisdiction):
        for rule in rule_set.get("rules") or []:
            outcome, detail = _evaluate_rule(rule, visit_type=visit_type, context=context)
            results.append(
                ComplianceRuleResult(
                    rule_id=str(rule.get("id") or ""),
                    outcome=outcome,
                    message=str(rule.get("message") or detail),
                    citations=[str(c) for c in (rule.get("citations") or [])],
                    legal_review_required=bool(rule.get("legal_review_required", True)),
                )
            )
    return results


def _evaluate_rule(
    rule: Dict[str, Any],
    *,
    visit_type: VisitType,
    context: Dict[str, Any],
) -> tuple[ComplianceOutcome, str]:
    failed = False
    failed_checks: List[str] = []
    for check in rule.get("checks") or []:
        kind = str(check.get("kind") or "")
        if kind == "informational":
            continue
        if kind == "require_visit_types":
            if context.get("controlled_substance") and visit_type.value not in (check.get("values") or []):
                failed = True
                failed_checks.append(kind)
        elif kind == "require_flag":
            flag = str(check.get("flag") or "")
            if not context.get(flag):
                failed = True
                failed_checks.append(flag)
        elif kind == "allow_originating_site":
            site = str(context.get("originating_site") or "")
            if site and site not in (check.get("values") or []):
                failed = True
                failed_checks.append(site)
        elif kind == "require_audio_only_listed":
            if visit_type == VisitType.AUDIO_ONLY and not context.get("audio_only_cms_listed"):
                failed = True
                failed_checks.append("audio_only_not_listed")
    if not failed:
        return ComplianceOutcome.OK, "ok"
    when_failed = str(rule.get("outcome_when_failed") or "warn")
    if when_failed == "block":
        return ComplianceOutcome.BLOCK, ",".join(failed_checks) or "failed"
    if when_failed == "ok":
        return ComplianceOutcome.OK, ",".join(failed_checks)
    return ComplianceOutcome.WARN, ",".join(failed_checks)
