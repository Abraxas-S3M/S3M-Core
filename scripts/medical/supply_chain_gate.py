#!/usr/bin/env python3
"""CI entrypoint — SBOM licence gate and vulnerability allowlist validation (MX-39)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _fail(message: str) -> None:
    print(message, file=sys.stderr)
    sys.exit(1)


def cmd_licence(args: argparse.Namespace) -> None:
    from src.medical.supply_chain.licence_policy import evaluate_sbom_licences, load_licence_policy

    sbom_path = Path(args.sbom)
    policy = load_licence_policy(Path(args.policy) if args.policy else None)
    result = evaluate_sbom_licences(sbom_path, policy=policy)
    if result.reviews:
        print("::warning::MEDX licence review required:")
        for finding in result.reviews:
            print(
                f"  - {finding.component}@{finding.version or '?'} "
                f"license={finding.license_id} ({finding.detail or 'review'})"
            )
    if result.denies:
        print("MEDX licence policy denied linked runtime dependencies:", file=sys.stderr)
        for finding in result.denies:
            print(
                f"  - {finding.component}@{finding.version or '?'} license={finding.license_id}",
                file=sys.stderr,
            )
        _fail("licence gate failed")
    print(f"licence gate ok ({len(result.findings)} findings, 0 deny)")


def cmd_allowlist(args: argparse.Namespace) -> None:
    from src.medical.supply_chain.vuln_allowlist import load_vuln_allowlist, validate_allowlist_entries

    allowlist = load_vuln_allowlist(Path(args.allowlist) if args.allowlist else None)
    issues = validate_allowlist_entries(allowlist)
    if issues:
        for issue in issues:
            line = f"{issue.kind}: {issue.message}"
            if issue.entry_id:
                line = f"{issue.entry_id}: {line}"
            print(line, file=sys.stderr)
        _fail("vulnerability allowlist validation failed")
    print(f"vuln allowlist ok ({len(allowlist.exceptions)} exceptions)")


def cmd_pip_audit(args: argparse.Namespace) -> None:
    """Parse pip-audit JSON and apply allowlist (pip-audit itself runs in CI)."""
    from src.medical.supply_chain.vuln_allowlist import filter_audit_vulnerabilities, load_vuln_allowlist

    report_path = Path(args.report)
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        _fail("pip-audit report must be a JSON object")
    vuln_ids: list[str] = []
    deps = payload.get("dependencies")
    if isinstance(deps, list):
        for dep in deps:
            if not isinstance(dep, dict):
                continue
            for vuln in dep.get("vulns") or []:
                if isinstance(vuln, dict) and vuln.get("id"):
                    vuln_ids.append(str(vuln["id"]))
    allowlist = load_vuln_allowlist(Path(args.allowlist) if args.allowlist else None)
    remaining, issues = filter_audit_vulnerabilities(sorted(set(vuln_ids)), allowlist)
    if issues:
        for issue in issues:
            print(f"{issue.kind}: {issue.message}", file=sys.stderr)
        _fail("allowlist expired or invalid")
    if remaining:
        print("Unmitigated vulnerabilities in requirements-medx.lock:", file=sys.stderr)
        for vid in remaining:
            print(f"  - {vid}", file=sys.stderr)
        _fail("pip-audit gate failed")
    print("pip-audit gate ok")


def main() -> None:
    parser = argparse.ArgumentParser(description="MEDX supply-chain CI gates (MX-39)")
    sub = parser.add_subparsers(dest="command", required=True)

    lic = sub.add_parser("licence", help="Evaluate CycloneDX SBOM against licence policy")
    lic.add_argument("--sbom", required=True, help="Path to CycloneDX JSON")
    lic.add_argument("--policy", help="Override licence_policy.yaml path")
    lic.set_defaults(func=cmd_licence)

    allow = sub.add_parser("allowlist", help="Validate vulnerability allowlist entries")
    allow.add_argument("--allowlist", help="Override vuln_allowlist.yaml path")
    allow.set_defaults(func=cmd_allowlist)

    audit = sub.add_parser("pip-audit", help="Apply allowlist to pip-audit JSON report")
    audit.add_argument("--report", required=True, help="pip-audit JSON output path")
    audit.add_argument("--allowlist", help="Override vuln_allowlist.yaml path")
    audit.set_defaults(func=cmd_pip_audit)

    args = parser.parse_args()
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    args.func(args)


if __name__ == "__main__":
    main()
