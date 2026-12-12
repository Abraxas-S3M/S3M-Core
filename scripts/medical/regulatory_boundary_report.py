#!/usr/bin/env python3
"""Render MEDX device boundary report (MX-37)."""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from src.medical.regulatory.boundary import repo_root


def _criteria_summary(doc: dict) -> str:
    if doc.get("regulatory_class") != "non_device_cds":
        return "n/a"
    block = doc.get("fda_cds_criteria") or {}
    parts = []
    for key in ("c1", "c2", "c3", "c4"):
        entry = block.get(key) or {}
        met = "Y" if entry.get("met") else "N"
        parts.append(f"{key}:{met}")
    return ", ".join(parts)


def render_markdown() -> str:
    docs_by_stem = {
        path.stem: yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted((repo_root() / "docs/medical/intended_use").glob("*.yaml"))
        if path.name != "_schema.yaml"
    }
    lines = [
        "# MEDX device boundary register",
        "",
        "Engineering view of module regulatory class, audience, and FDA CDS criteria status.",
        "",
        "| Module | regulatory_class | audience | FDA CDS criteria | review_note |",
        "| --- | --- | --- | --- | --- |",
    ]
    for stem, doc in sorted(docs_by_stem.items()):
        module = str(doc.get("module") or stem)
        rc = doc.get("regulatory_class", "")
        aud = doc.get("audience", "")
        crit = _criteria_summary(doc)
        note = str(doc.get("review_note", "")).replace("|", "/").replace("\n", " ")
        lines.append(f"| {module} | {rc} | {aud} | {crit} | {note} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render device boundary markdown report")
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_root() / "docs/medical/regulatory/DEVICE_BOUNDARY.md",
    )
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_markdown(), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
