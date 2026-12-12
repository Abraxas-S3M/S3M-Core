#!/usr/bin/env python3
"""Scan MEDX stores and write configs/medical/data_inventory.yaml (MX-44)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.lifecycle.inventory import (  # noqa: E402
    discover_medx_stores,
    render_inventory_yaml,
    validate_inventory_complete,
    load_data_inventory,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX data inventory scan (MX-44).")
    parser.add_argument(
        "--out",
        type=Path,
        default=_REPO / "configs" / "medical" / "data_inventory.yaml",
    )
    parser.add_argument("--check", action="store_true", help="Validate existing inventory only.")
    args = parser.parse_args()

    discovered = discover_medx_stores()
    if args.check:
        gaps = validate_inventory_complete(load_data_inventory(args.out), discovered=discovered)
        if gaps:
            for gap in gaps:
                print(gap, file=sys.stderr)
            return 1
        print(f"inventory complete ({len(discovered)} stores)")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_inventory_yaml(discovered), encoding="utf-8")
    print(f"wrote {args.out} ({len(discovered)} stores)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
