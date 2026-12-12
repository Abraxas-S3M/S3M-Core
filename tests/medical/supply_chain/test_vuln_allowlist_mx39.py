"""MX-39 — vulnerability allowlist expiry and pip-audit filtering."""

from __future__ import annotations

from datetime import date

import pytest

from src.medical.supply_chain.vuln_allowlist import (
    VulnAllowlist,
    VulnException,
    filter_audit_vulnerabilities,
    load_vuln_allowlist,
    validate_allowlist_entries,
)


def test_empty_allowlist_valid() -> None:
    allowlist = load_vuln_allowlist()
    assert validate_allowlist_entries(allowlist) == []


def test_expired_entry_fails_validation() -> None:
    allowlist = VulnAllowlist(
        exceptions=[
            VulnException(
                id="CVE-2099-0001",
                reason="synthetic test",
                owner="medx-security",
                expires=date(2020, 1, 1),
            )
        ]
    )
    issues = validate_allowlist_entries(allowlist, today=date(2026, 1, 1))
    assert any(i.kind == "expired" for i in issues)


def test_active_exception_filters_audit_ids() -> None:
    allowlist = VulnAllowlist(
        exceptions=[
            VulnException(
                id="CVE-2099-0002",
                reason="transitive noise",
                owner="platform",
                expires=date(2099, 12, 31),
            )
        ]
    )
    remaining, issues = filter_audit_vulnerabilities(
        ["CVE-2099-0002", "CVE-2099-0003"],
        allowlist,
        today=date(2026, 1, 1),
    )
    assert not issues
    assert remaining == ["CVE-2099-0003"]


def test_expired_exception_blocks_filter_even_without_match() -> None:
    allowlist = VulnAllowlist(
        exceptions=[
            VulnException(
                id="CVE-2099-0004",
                reason="stale",
                owner="platform",
                expires=date(2024, 1, 1),
            )
        ]
    )
    remaining, issues = filter_audit_vulnerabilities([], allowlist, today=date(2026, 1, 1))
    assert issues
    assert remaining == []
