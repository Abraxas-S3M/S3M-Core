#!/usr/bin/env python3
"""Build dated MEDX compliance evidence packs (MX-46)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.compliance.evidence_pack import build_evidence_pack  # noqa: E402
from src.medical.compliance.loader import load_compliance_controls  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX evidence pack builder (MX-46).")
    parser.add_argument(
        "--framework",
        required=True,
        choices=("hipaa", "soc2", "hitrust", "rmf"),
    )
    parser.add_argument(
        "--controls",
        type=Path,
        default=_REPO / "configs" / "medical" / "compliance_controls.yaml",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=_REPO / "reports" / "compliance_packs",
        help="Parent directory for dated pack folders (gitignored at operator runtime).",
    )
    parser.add_argument(
        "--junit",
        type=Path,
        default=_REPO / "reports" / "medx-junit.xml",
    )
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args()

    controls = load_compliance_controls(args.controls)
    try:
        result = build_evidence_pack(
            controls,
            args.framework,
            out_parent=args.out_dir,
            junit_path=args.junit,
            zip_pack=not args.no_zip,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Pack directory: {result.output_dir}")
    print(f"Manifest: {result.manifest_path}")
    print(f"Controls: {result.control_count}")
    if result.zip_path:
        print(f"Zip: {result.zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
