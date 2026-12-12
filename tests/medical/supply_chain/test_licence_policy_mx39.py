"""MX-39 — licence policy evaluation on synthetic CycloneDX SBOMs."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.supply_chain.licence_policy import (
    LicenceDisposition,
    classify_license,
    evaluate_sbom_licences,
    load_licence_policy,
)
from src.medical.supply_chain.sbom import load_cyclonedx_document

_FIXTURE_DIR = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "supply_chain"


def test_classify_allow_and_deny() -> None:
    policy = load_licence_policy()
    assert classify_license("MIT", policy) == LicenceDisposition.ALLOW
    assert classify_license("MPL-2.0", policy) == LicenceDisposition.ALLOW
    assert classify_license("GPL-3.0-only", policy) == LicenceDisposition.DENY
    assert classify_license("LGPL-3.0-or-later", policy) == LicenceDisposition.REVIEW


def test_data_licence_not_runtime_gate() -> None:
    policy = load_licence_policy()
    assert classify_license("ODbL-1.0", policy) == LicenceDisposition.DATA
    path = _FIXTURE_DIR / "synthetic_sbom_review.json"
    result = evaluate_sbom_licences(load_cyclonedx_document(path), policy=policy)
    assert result.ok
    assert len(result.reviews) == 1
    assert result.reviews[0].license_id == "LGPL-3.0-or-later"


def test_allow_fixture_passes() -> None:
    path = _FIXTURE_DIR / "synthetic_sbom_allow.json"
    result = evaluate_sbom_licences(path)
    assert result.ok
    assert not result.denies
    assert not result.reviews


def test_deny_fixture_fails() -> None:
    path = _FIXTURE_DIR / "synthetic_sbom_deny.json"
    result = evaluate_sbom_licences(path)
    assert not result.ok
    assert len(result.denies) == 1
    assert result.denies[0].license_id == "GPL-3.0-only"


def test_missing_licence_requires_review() -> None:
    policy = load_licence_policy()
    from src.medical.supply_chain.sbom import CycloneDxDocument, SbomComponent

    doc = CycloneDxDocument(components=[SbomComponent(name="mystery-pkg", version="0.0.0", licenses=[])])
    result = evaluate_sbom_licences(doc, policy=policy)
    assert result.ok
    assert len(result.reviews) == 1
    assert result.reviews[0].license_id == "UNDECLARED"
