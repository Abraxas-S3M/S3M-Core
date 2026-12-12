#!/usr/bin/env python3
"""Generate draft Section 508 / WCAG ACR for MEDX demo surfaces (MX-46)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.compliance.acr import render_acr_draft_markdown  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX ACR draft generator (MX-46).")
    parser.add_argument(
        "--out",
        type=Path,
        default=_REPO / "docs" / "medical" / "accessibility" / "ACR_DRAFT.md",
    )
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_acr_draft_markdown(), encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
