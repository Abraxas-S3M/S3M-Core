#!/usr/bin/env python3
"""Export the full MEDX API OpenAPI document (MX-53)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Write MEDX OpenAPI JSON")
    parser.add_argument("--out", required=True, help="Output path for openapi.json")
    args = parser.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    from src.api.server import app

    spec = app.openapi()
    out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()