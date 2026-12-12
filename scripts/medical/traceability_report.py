#!/usr/bin/env python3
"""Validate and render MEDX design-control traceability report (MX-38)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.design_controls.impact import render_change_impact  # noqa: E402
from src.medical.design_controls.paths import design_controls_root, repo_root  # noqa: E402
from src.medical.design_controls.traceability import (  # noqa: E402
    render_traceability_html,
    render_traceability_markdown,
    validate_traceability,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX IEC 62304 traceability validation and report.")
    parser.add_argument(
        "--out-md",
        type=Path,
        default=design_controls_root() / "TRACEABILITY.md",
    )
    parser.add_argument(
        "--out-html",
        type=Path,
        default=design_controls_root() / "TRACEABILITY.html",
    )
    parser.add_argument(
        "--impact",
        metavar="GIT_REF",
        help="Also write change-impact markdown for GIT_REF…HEAD (e.g. origin/main).",
    )
    args = parser.parse_args()

    errors = validate_traceability()
    markdown = render_traceability_markdown(validation_errors=errors or None)
    html_doc = render_traceability_html(markdown)

    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(markdown, encoding="utf-8")
    args.out_html.write_text(html_doc, encoding="utf-8")
    print(f"Wrote {args.out_md}")
    print(f"Wrote {args.out_html}")

    if args.impact:
        impact_md = render_change_impact(args.impact, repo=repo_root())
        impact_path = design_controls_root() / "CHANGE_IMPACT.md"
        impact_path.write_text(impact_md, encoding="utf-8")
        print(f"Wrote {impact_path}")

    if errors:
        print(f"Traceability validation failed ({len(errors)} issues).", file=sys.stderr)
        for err in errors[:25]:
            print(f"  - {err}", file=sys.stderr)
        if len(errors) > 25:
            print(f"  … and {len(errors) - 25} more", file=sys.stderr)
        return 1
    print("Traceability validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
