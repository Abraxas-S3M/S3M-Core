#!/usr/bin/env python3
"""Operator helper: PMC bulk OA XML via NLM PMC Cloud Service (AWS Open Data).

NLM moved bulk article files off FTP to the PMC Cloud Service (Open Data on AWS).
Single-article retrieval in MEDX uses NCBI E-utilities efetch (db=pmc); this script
documents the bulk bucket for operators mirroring OA corpora offline.

Mission context: edge deployments may prefetch OA XML during controlled sync windows
instead of per-request efetch during clinical sessions.
"""

from __future__ import annotations

import argparse
import sys

# Confirmed in NLM PMC on AWS documentation (Aug 2026 migration).
PMC_OPEN_DATA_BUCKET = "pmc-oa-opendata"
PMC_OPEN_DATA_REGION = "us-east-1"
PMC_MANIFEST_PREFIX = "oa_bulk/oa_comm/xml/"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PMC Cloud Service bulk sync hints (operator).")
    parser.add_argument(
        "--list-prefix",
        action="store_true",
        help="Print the recommended S3 prefix for OA XML bulk objects.",
    )
    parser.add_argument(
        "--example-sync",
        action="store_true",
        help="Print an example aws s3 sync command (credentials via environment/role).",
    )
    args = parser.parse_args(argv)
    if not args.list_prefix and not args.example_sync:
        parser.print_help()
        return 0
    if args.list_prefix:
        print(f"s3://{PMC_OPEN_DATA_BUCKET}/{PMC_MANIFEST_PREFIX}")
    if args.example_sync:
        dest = "./data/medical/pmc_oa_bulk/"
        print(
            f"aws s3 sync s3://{PMC_OPEN_DATA_BUCKET}/{PMC_MANIFEST_PREFIX} {dest} "
            f"--region {PMC_OPEN_DATA_REGION} --no-sign-request"
        )
        print("# DRAFT — verify prefix against https://www.ncbi.nlm.nih.gov/pmc/tools/pmcaws/")
    return 0


if __name__ == "__main__":
    sys.exit(main())