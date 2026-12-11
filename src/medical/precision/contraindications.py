"""Patient-condition contraindication table for treatment routes (hard stops before scoring)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Sequence

import yaml

_RULES_PATH = Path("configs/medical/precision_contraindications.yaml")


def _token_matches(rule_token: str, route_token: str) -> bool:
    if rule_token == route_token:
        return True
    if rule_token.endswith("*") and route_token.startswith(rule_token[:-1]):
        return True
    return False


def contraindication_messages(
    route_tokens: Sequence[str],
    patient_conditions: Iterable[str],
    *,
    path: Path | None = None,
) -> List[str]:
    cfg = yaml.safe_load((path or _RULES_PATH).read_text(encoding="utf-8"))
    cond_set = {c.strip().lower() for c in patient_conditions if c and str(c).strip()}
    if not cond_set:
        return []
    msgs: List[str] = []
    for rule in cfg.get("rules") or []:
        rule_conds = {str(x).strip().lower() for x in (rule.get("patient_conditions") or [])}
        if not rule_conds.intersection(cond_set):
            continue
        tokens = [str(t).lower() for t in (rule.get("route_tokens") or [])]
        if any(_token_matches(rt, tok) for rt in route_tokens for tok in tokens):
            msgs.append(str(rule.get("message") or "route contraindicated"))
    return msgs
