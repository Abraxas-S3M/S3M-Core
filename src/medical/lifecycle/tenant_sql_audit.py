"""Static audit — SQL in MEDX stores should filter patient tables by tenant_id."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence, Set

_REPO = Path(__file__).resolve().parents[3]
_MEDICAL_SRC = _REPO / "src" / "medical"

# Tables that are legitimately global (schema migrations, reference data).
GLOBAL_TABLE_ALLOWLIST: Set[str] = {
    "schema_migrations",
    "platform_audit",
    "sqlite_sequence",
    "medx_cohort_definitions",
    "source_heads",
}

_SELECT_RE = re.compile(
    r"""SELECT\b[\s\S]*?\bFROM\s+[`"']?(\w+)[`"']?""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TenantSqlFinding:
    file: str
    table: str
    line: int
    snippet: str
    reason: str


def _patient_table(name: str) -> bool:
    lowered = name.lower()
    if lowered in GLOBAL_TABLE_ALLOWLIST:
        return False
    if lowered.endswith("_meta") or lowered.startswith("sqlite_"):
        return False
    hints = ("patient", "visit", "delivery", "grant", "schedule", "profile", "case", "cohort")
    return any(h in lowered for h in hints)


def audit_store_sql_sources(
    *,
    medical_src: Path | None = None,
    extra_allowlist: Sequence[str] | None = None,
) -> List[TenantSqlFinding]:
    """Flag SELECT statements on patient-ish tables missing tenant_id in the same statement."""
    root = medical_src or _MEDICAL_SRC
    allow = set(GLOBAL_TABLE_ALLOWLIST) | set(extra_allowlist or [])
    findings: List[TenantSqlFinding] = []

    for py_path in sorted(root.rglob("*.py")):
        if "test_" in py_path.name:
            continue
        text = py_path.read_text(encoding="utf-8")
        if "store" not in py_path.name and "/store/" not in str(py_path):
            # Focus on persistence layers to limit false positives.
            if py_path.name != "store.py" and "Store" not in text:
                continue
        for match in _SELECT_RE.finditer(text):
            table = match.group(1)
            if table.lower() in allow or not _patient_table(table):
                continue
            tail = text[match.start() : match.start() + 480]
            if re.search(r"\btenant_id\b", tail, re.IGNORECASE):
                continue
            snippet = match.group(0)
            line = text[: match.start()].count("\n") + 1
            try:
                rel_file = str(py_path.relative_to(_REPO))
            except ValueError:
                rel_file = str(py_path)
            findings.append(
                TenantSqlFinding(
                    file=rel_file,
                    table=table,
                    line=line,
                    snippet=snippet[:240].replace("\n", " "),
                    reason="SELECT on patient table without tenant_id filter in same statement",
                )
            )
    return findings
