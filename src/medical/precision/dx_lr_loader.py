"""Versioned curated likelihood-ratio tables (synthetic demo only in git)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

from src.medical.precision.diagnostic_confidence import Candidate
from src.medical.regulatory.boundary import load_regulatory_boundary_config

_TABLE_ROOT = Path(__file__).resolve().parents[3] / "configs" / "medical" / "dx_lr_tables"


class LrTableError(ValueError):
    pass


def _parse_lr_pair(raw: Any, *, finding: str, dx_id: str) -> Tuple[float, float]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise LrTableError(f"invalid_lr_pair:{dx_id}:{finding}")
    try:
        pos = float(raw[0])
        neg = float(raw[1])
    except (TypeError, ValueError) as exc:
        raise LrTableError(f"invalid_lr_numeric:{dx_id}:{finding}") from exc
    if pos <= 0 or neg <= 0:
        raise LrTableError(f"lr_must_be_positive:{dx_id}:{finding}")
    return pos, neg


def load_lr_table(table_id: str, *, root: Path | None = None) -> Dict[str, Any]:
    base = root or _TABLE_ROOT
    path = base / f"{table_id}.yaml"
    if not path.is_file():
        raise LrTableError(f"lr_table_not_found:{table_id}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise LrTableError(f"lr_table_read_failed:{table_id}") from exc
    if not isinstance(raw, dict):
        raise LrTableError(f"lr_table_invalid:{table_id}")
    if str(raw.get("table_id") or "") != table_id:
        raise LrTableError(f"lr_table_id_mismatch:{table_id}")
    status = str(raw.get("status") or "approved").strip().lower()
    mode = str((load_regulatory_boundary_config() or {}).get("mode") or "synthetic_engineering")
    if status == "draft" and mode == "clinical":
        raise LrTableError(f"lr_table_draft_blocked_in_clinical_mode:{table_id}")
    if status == "draft":
        for row in raw.get("candidates") or []:
            if not isinstance(row, dict):
                continue
            cites = row.get("citations") or raw.get("citations")
            if not cites:
                raise LrTableError(f"lr_table_draft_missing_citations:{table_id}")
    return raw


def table_to_candidates(table: Dict[str, Any]) -> List[Candidate]:
    rows = table.get("candidates")
    if not isinstance(rows, list) or not rows:
        raise LrTableError("lr_table_missing_candidates")
    out: List[Candidate] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        dx_id = str(row.get("dx_id") or "").strip()
        if not dx_id:
            continue
        try:
            pretest = float(row.get("pretest", 0))
        except (TypeError, ValueError) as exc:
            raise LrTableError(f"invalid_pretest:{dx_id}") from exc
        pretest = min(max(pretest, 1e-6), 1 - 1e-6)
        lr_map: Dict[str, Tuple[float, float]] = {}
        lr_raw = row.get("lr") or {}
        if isinstance(lr_raw, dict):
            for finding, pair in lr_raw.items():
                lr_map[str(finding)] = _parse_lr_pair(pair, finding=str(finding), dx_id=dx_id)
        out.append(Candidate(dx_id=dx_id, pretest=pretest, lr=lr_map))
    if not out:
        raise LrTableError("lr_table_no_valid_candidates")
    return out


def table_other_mass(table: Dict[str, Any], *, default: float = 0.1) -> float:
    try:
        val = float(table.get("other_mass", default))
    except (TypeError, ValueError):
        return default
    return min(max(val, 0.0), 0.5)


def table_available_tests(table: Dict[str, Any]) -> List[str]:
    tests = table.get("available_tests")
    if not isinstance(tests, list):
        return []
    return [str(t) for t in tests if t]
