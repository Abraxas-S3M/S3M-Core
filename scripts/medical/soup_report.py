#!/usr/bin/env python3
"""Render MEDX SOUP list from CycloneDX SBOM and medx_sources.yaml (MX-38)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.design_controls.paths import design_controls_root, repo_root  # noqa: E402
from src.medical.design_controls.soup import build_soup_markdown, load_cyclonedx_sbom, load_medx_sources  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Build MEDX SOUP markdown from offline SBOM inputs.")
    parser.add_argument(
        "--sbom",
        type=Path,
        required=True,
        help="Path to CycloneDX JSON (e.g. MX-39 artifact or scripts/medical/upstream_sbom output).",
    )
    parser.add_argument(
        "--sources",
        type=Path,
        default=repo_root() / "configs" / "medical" / "medx_sources.yaml",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=design_controls_root() / "SOUP.md",
    )
    args = parser.parse_args()

    if not args.sbom.is_file():
        print(f"SBOM not found: {args.sbom}", file=sys.stderr)
        return 2

    markdown = build_soup_markdown(sbom=load_cyclonedx_sbom(args.sbom), sources=load_medx_sources(args.sources))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(markdown, encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
