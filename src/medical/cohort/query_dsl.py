"""Allowlisted declarative cohort query — rejects SQL and unsupported expressions."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Set, Tuple

from src.medical.cohort.errors import MedxCohortValidationError

ALLOWED_EXPRESSION_TYPES: Set[str] = {
    "and",
    "or",
    "not",
    "event_occurs",
    "age_gte",
    "age_lte",
    "field_present",
    "field_eq",
}

FORBIDDEN_TOKENS = re.compile(
    r"\b(select|insert|update|delete|drop|union|exec|execute|;\s*)\b",
    re.IGNORECASE,
)

ALLOWED_CASE_FIELDS = frozenset(
    {
        "age_years",
        "index_event_concept_id",
        "outcome_observed",
        "follow_up_complete",
        "hba1c_baseline",
        "on_metformin",
    }
)

ALLOWED_MEASURES = frozenset(
    {
        "count_eligible",
        "count_outcome_observed",
        "mean_hba1c_baseline",
    }
)


def _walk_expr(node: Any, *, path: str) -> None:
    if not isinstance(node, dict):
        raise MedxCohortValidationError(f"{path}: expression must be an object")
    raw = json.dumps(node)
    if FORBIDDEN_TOKENS.search(raw):
        raise MedxCohortValidationError(f"{path}: forbidden SQL-like token in expression")
    expr_type = node.get("type")
    if expr_type not in ALLOWED_EXPRESSION_TYPES:
        raise MedxCohortValidationError(f"{path}: unsupported expression type {expr_type!r}")
    if expr_type in ("and", "or"):
        children = node.get("operands")
        if not isinstance(children, list) or len(children) < 1:
            raise MedxCohortValidationError(f"{path}: {expr_type} requires non-empty operands list")
        for i, child in enumerate(children):
            _walk_expr(child, path=f"{path}/{expr_type}[{i}]")
    elif expr_type == "not":
        _walk_expr(node.get("operand"), path=f"{path}/not")
    elif expr_type == "event_occurs":
        cid = node.get("concept_id")
        if not cid or not isinstance(cid, str):
            raise MedxCohortValidationError(f"{path}: event_occurs requires concept_id string")
    elif expr_type in ("age_gte", "age_lte"):
        if not isinstance(node.get("years"), (int, float)):
            raise MedxCohortValidationError(f"{path}: {expr_type} requires numeric years")
    elif expr_type == "field_present":
        field = node.get("field")
        if field not in ALLOWED_CASE_FIELDS:
            raise MedxCohortValidationError(f"{path}: field {field!r} not allowlisted")
    elif expr_type == "field_eq":
        field = node.get("field")
        if field not in ALLOWED_CASE_FIELDS:
            raise MedxCohortValidationError(f"{path}: field {field!r} not allowlisted")
        if "value" not in node:
            raise MedxCohortValidationError(f"{path}: field_eq requires value")


def validate_declarative_query(query: Dict[str, Any]) -> None:
    """Structural validation only — compiler uses the same tree for deterministic evaluation."""
    if not isinstance(query, dict):
        raise MedxCohortValidationError("declarative_query must be an object")
    if query.get("dialect") != "medx_cohort_dsl_v1":
        raise MedxCohortValidationError("declarative_query.dialect must be medx_cohort_dsl_v1")
    root = query.get("root")
    if root is None:
        raise MedxCohortValidationError("declarative_query.root is required")
    _walk_expr(root, path="root")
    measures = query.get("aggregate_measures") or []
    if not isinstance(measures, list):
        raise MedxCohortValidationError("aggregate_measures must be a list")
    for m in measures:
        if str(m) not in ALLOWED_MEASURES:
            raise MedxCohortValidationError(f"aggregate measure {m!r} not allowlisted")


def compile_query_digest(query: Dict[str, Any]) -> str:
    """Deterministic digest for reproducibility checks across runs."""
    validate_declarative_query(query)
    canonical = json.dumps(query, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def eval_expr(node: Dict[str, Any], case: Dict[str, Any]) -> bool:
    expr_type = node["type"]
    if expr_type == "and":
        return all(eval_expr(c, case) for c in node["operands"])
    if expr_type == "or":
        return any(eval_expr(c, case) for c in node["operands"])
    if expr_type == "not":
        return not eval_expr(node["operand"], case)
    if expr_type == "event_occurs":
        return str(case.get("index_event_concept_id") or "") == str(node["concept_id"])
    if expr_type == "age_gte":
        return float(case.get("age_years") or 0) >= float(node["years"])
    if expr_type == "age_lte":
        return float(case.get("age_years") or 0) <= float(node["years"])
    if expr_type == "field_present":
        field = node["field"]
        val = case.get(field)
        return val is not None and val != ""
    if expr_type == "field_eq":
        return case.get(node["field"]) == node["value"]
    raise MedxCohortValidationError(f"eval: unsupported type {expr_type!r}")


def eval_rules(rules: List[Dict[str, Any]], case: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Return (all_pass, failure_reasons). Empty rules list passes."""
    reasons: List[str] = []
    for i, rule in enumerate(rules):
        expr = rule.get("expr") if isinstance(rule, dict) else None
        label = str(rule.get("label") or f"rule_{i}")
        if not isinstance(expr, dict):
            reasons.append(f"{label}: malformed")
            continue
        _walk_expr(expr, path=f"rule[{i}]")
        if not eval_expr(expr, case):
            reasons.append(label)
    return (len(reasons) == 0, reasons)