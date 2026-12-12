#!/usr/bin/env python3
"""Render MEDX compliance GAPS.md from the controls register (MX-46)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.compliance.gaps import render_gaps_markdown  # noqa: E402
from src.medical.compliance.loader import load_compliance_controls  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX compliance gap report (MX-46).")
    parser.add_argument(
        "--controls",
        type=Path,
        default=_REPO / "configs" / "medical" / "compliance_controls.yaml",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=_REPO / "docs" / "medical" / "compliance" / "GAPS.md",
    )
    args = parser.parse_args()

    doc = load_compliance_controls(args.controls)
    markdown = render_gaps_markdown(doc)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(markdown, encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
