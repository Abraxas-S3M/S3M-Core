#!/usr/bin/env python3
"""Validate multipart plumbing using tiny quarantine metadata (no weights)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.acquisition.sovereign_nine.catalog import load_catalog  # noqa: E402
from src.acquisition.sovereign_nine.multipart_probe import run_metadata_multipart_probe  # noqa: E402
from src.storage.object_storage import ObjectStorageConnector  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Sovereign Nine metadata multipart probe.")
    parser.add_argument("--emulated", action="store_true", help="Use local emulated object storage (offline).")
    parser.add_argument("--model-id", default="gpt_oss_120b", help="Catalog model_id for probe path.")
    parser.add_argument("--output", default="reports/sovereign_nine_multipart_probe.json")
    parser.add_argument(
        "--test-prefix",
        default="s3m-core-models/00-manifests/_multipart_probe_tests",
        help="Temporary R2 prefix (clean up only objects you create here)",
    )
    args = parser.parse_args()

    catalog = load_catalog()
    if args.emulated:
        connector = ObjectStorageConnector(emulation_root=Path("/tmp/s3m-sovereign-nine-emulated"))
    else:
        connector = ObjectStorageConnector.from_env()

    result = run_metadata_multipart_probe(
        connector,
        model_id=args.model_id,
        root_prefix=catalog.root_prefix,
        test_prefix=args.test_prefix,
    )
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"written": str(out), "uploaded": result.uploaded}))
    return 0 if result.uploaded else 2


if __name__ == "__main__":
    raise SystemExit(main())