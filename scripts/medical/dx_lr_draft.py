#!/usr/bin/env python3
"""Draft a likelihood-ratio table from literature records (MX-52) — clinician approval required."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from src.medical.disease_knowledge.lr_draft import assemble_table, extract_sens_spec_from_payload


def _literature_rows(presentation: str) -> list[dict]:
    """PubMed via knowledge service when live; tests pass --fixture-json."""
    from src.medical.knowledge.service import get_knowledge_service

    svc = get_knowledge_service()
    records = svc.search("pubmed", presentation)
    rows: list[dict] = []
    for rec in records[:5]:
        parsed = extract_sens_spec_from_payload(rec.payload)
        if not parsed:
            continue
        sens, spec, cites = parsed
        rows.append(
            {
                "dx_id": str(rec.payload.get("dx_id") or "candidate_dx"),
                "finding": str(rec.payload.get("finding") or "index_finding"),
                "pretest": float(rec.payload.get("pretest") or 0.05),
                "sensitivity": sens,
                "specificity": spec,
                "citations": cites,
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Draft DX LR table from literature (MX-52)")
    parser.add_argument("--presentation", required=True, help="Clinical presentation text")
    parser.add_argument("--table-id", required=True, help="Output table_id")
    parser.add_argument("--out", required=True, type=Path, help="Output YAML path")
    parser.add_argument("--fixture-json", type=Path, help="Recorded literature rows for offline drafting")
    args = parser.parse_args()

    if args.fixture_json:
        rows = json.loads(args.fixture_json.read_text(encoding="utf-8"))
    else:
        rows = _literature_rows(args.presentation)
    table = assemble_table(table_id=args.table_id, presentation=args.presentation, rows=rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(yaml.safe_dump(table, sort_keys=False), encoding="utf-8")
    print(f"wrote draft table {args.table_id} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())