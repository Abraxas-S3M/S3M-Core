#!/usr/bin/env python3
"""Draft per-module requirements YAML from intended-use documents (MX-38)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.medical.design_controls.intended_use import list_intended_use_modules  # noqa: E402
from src.medical.design_controls.requirements import (  # noqa: E402
    draft_all_requirements,
    modules_missing_requirements_files,
    write_requirements_document,
)
from src.medical.design_controls.paths import requirements_dir  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Draft MEDX requirements registry entries from intended use.")
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write docs/medical/design_controls/requirements/<module>.yaml files.",
    )
    parser.add_argument(
        "--module",
        action="append",
        dest="modules",
        help="Limit drafting to one or more module slugs.",
    )
    parser.add_argument(
        "--skip-collect",
        action="store_true",
        help="Do not run pytest collection (uses fallback intended-use schema test only).",
    )
    args = parser.parse_args()

    known: set[str] | None = None
    if args.skip_collect:
        known = {
            "tests/medical/test_intended_use_files.py::test_intended_use_documents_match_schema"
        }

    modules = args.modules or list_intended_use_modules()
    if not args.skip_collect:
        print("Drafting with per-module pytest collection…", file=sys.stderr)
    drafted = draft_all_requirements(known_nodes=known)
    selected = {m: drafted[m] for m in modules if m in drafted}

    if args.write:
        requirements_dir().mkdir(parents=True, exist_ok=True)
        for module, doc in sorted(selected.items()):
            path = write_requirements_document(module, doc)
            print(f"Wrote {path}")
    else:
        missing = modules_missing_requirements_files()
        print(f"Modules: {len(modules)}; missing requirement files: {len(missing)}")
        if missing:
            print("Missing:", ", ".join(missing[:10]), "…" if len(missing) > 10 else "")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
