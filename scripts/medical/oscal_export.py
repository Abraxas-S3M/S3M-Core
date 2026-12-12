#!/usr/bin/env python3
"""Export MEDX OSCAL component-definition and SSP skeleton (MX-46)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.compliance.loader import load_compliance_controls  # noqa: E402
from src.medical.compliance.oscal import (  # noqa: E402
    build_component_definition,
    build_ssp_skeleton,
    validate_component_definition_minimal,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX OSCAL export (MX-46).")
    parser.add_argument(
        "--controls",
        type=Path,
        default=_REPO / "configs" / "medical" / "compliance_controls.yaml",
    )
    parser.add_argument(
        "--component-out",
        type=Path,
        default=_REPO / "docs" / "medical" / "compliance" / "oscal_component_definition.json",
    )
    parser.add_argument(
        "--ssp-out",
        type=Path,
        default=_REPO / "docs" / "medical" / "compliance" / "oscal_ssp_skeleton.json",
    )
    args = parser.parse_args()

    controls_doc = load_compliance_controls(args.controls)
    component = build_component_definition(controls_doc)
    ssp = build_ssp_skeleton()
    errors = validate_component_definition_minimal(component)
    if errors:
        print("OSCAL validation failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    args.component_out.parent.mkdir(parents=True, exist_ok=True)
    args.component_out.write_text(json.dumps(component, indent=2) + "\n", encoding="utf-8")
    args.ssp_out.write_text(json.dumps(ssp, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.component_out}")
    print(f"Wrote {args.ssp_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
