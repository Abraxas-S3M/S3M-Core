#!/usr/bin/env python3
"""Render MEDX compliance evidence report; exit non-zero when evidence pointers are broken."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.compliance.loader import (  # noqa: E402
    load_compliance_controls,
    load_intended_use_registry,
    validate_compliance_controls_document,
    validate_intended_use_registry_document,
)
from src.medical.compliance.modules import repo_root  # noqa: E402
from src.medical.compliance.report import render_compliance_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX compliance evidence report (MX-33).")
    parser.add_argument(
        "--registry",
        type=Path,
        default=repo_root() / "configs" / "medical" / "intended_use_registry.yaml",
    )
    parser.add_argument(
        "--controls",
        type=Path,
        default=repo_root() / "configs" / "medical" / "compliance_controls.yaml",
    )
    parser.add_argument(
        "--out-md",
        type=Path,
        default=repo_root() / "docs" / "medical" / "compliance_evidence_report.md",
    )
    parser.add_argument(
        "--out-html",
        type=Path,
        default=repo_root() / "docs" / "medical" / "compliance_evidence_report.html",
    )
    parser.add_argument("--stdout", action="store_true", help="Print markdown to stdout.")
    args = parser.parse_args()

    registry = load_intended_use_registry(args.registry)
    controls = load_compliance_controls(args.controls)
    errors: list[str] = []
    errors.extend(validate_intended_use_registry_document(registry))
    errors.extend(validate_compliance_controls_document(controls))

    markdown, html_doc = render_compliance_report(registry, controls, validation_errors=errors or None)

    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(markdown, encoding="utf-8")
    args.out_html.write_text(html_doc, encoding="utf-8")

    if args.stdout:
        print(markdown)
    else:
        print(f"Wrote {args.out_md}")
        print(f"Wrote {args.out_html}")

    if errors:
        print(f"Validation failed ({len(errors)} issues).", file=sys.stderr)
        for err in errors[:20]:
            print(f"  - {err}", file=sys.stderr)
        if len(errors) > 20:
            print(f"  … and {len(errors) - 20} more", file=sys.stderr)
        return 1
    print("Compliance evidence validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
