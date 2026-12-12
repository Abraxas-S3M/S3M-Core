"""Evaluate CycloneDX licence metadata against configs/medical/licence_policy.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from src.medical.supply_chain.sbom import CycloneDxDocument, SbomComponent, load_cyclonedx_document


class LicenceDisposition(str, Enum):
    ALLOW = "allow"
    REVIEW = "review_required"
    DENY = "deny"
    DATA = "data_only"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class LicencePolicy:
    allow: frozenset[str]
    review_required: frozenset[str]
    deny_linked_runtime: frozenset[str]
    data_licences: frozenset[str]
    file_level_copyleft_ok: frozenset[str]

    @classmethod
    def from_mapping(cls, doc: Mapping[str, Any]) -> LicencePolicy:
        def _set(key: str) -> frozenset[str]:
            values = doc.get(key) or []
            if not isinstance(values, list):
                raise ValueError(f"{key} must be a list")
            return frozenset(str(v).strip() for v in values if str(v).strip())

        data_ids: set[str] = set()
        for row in doc.get("data_licences") or []:
            if isinstance(row, dict) and row.get("id"):
                data_ids.add(str(row["id"]).strip())
        return cls(
            allow=_set("allow"),
            review_required=_set("review_required"),
            deny_linked_runtime=_set("deny_linked_runtime"),
            data_licences=frozenset(data_ids),
            file_level_copyleft_ok=_set("file_level_copyleft_ok"),
        )


@dataclass
class ComponentLicenceFinding:
    component: str
    version: str | None
    license_id: str
    disposition: LicenceDisposition
    detail: str = ""


@dataclass
class LicenceEvaluationResult:
    findings: list[ComponentLicenceFinding] = field(default_factory=list)

    @property
    def denies(self) -> list[ComponentLicenceFinding]:
        return [f for f in self.findings if f.disposition == LicenceDisposition.DENY]

    @property
    def reviews(self) -> list[ComponentLicenceFinding]:
        return [f for f in self.findings if f.disposition == LicenceDisposition.REVIEW]

    @property
    def ok(self) -> bool:
        return not self.denies


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def load_licence_policy(path: Path | None = None) -> LicencePolicy:
    policy_path = path or _repo_root() / "configs" / "medical" / "licence_policy.yaml"
    raw = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{policy_path}: policy root must be a mapping")
    return LicencePolicy.from_mapping(raw)


def _normalize_spdx(license_id: str) -> str:
    token = license_id.strip()
    if not token:
        return "UNKNOWN"
    upper = token.upper()
    if upper in {"UNKNOWN", "NONE", "N/A"}:
        return "UNKNOWN"
    # pip / PyPI sometimes emit "License :: OSI Approved :: MIT License"
    if "MIT" in token and "License" in token:
        return "MIT"
    if "APACHE SOFTWARE LICENSE" in upper or token.startswith("Apache 2"):
        return "Apache-2.0"
    if "BSD LICENSE" in upper or "BSD-3" in upper:
        return "BSD-3-Clause"
    if "BSD-2" in upper:
        return "BSD-2-Clause"
    if "GNU GENERAL PUBLIC LICENSE" in upper and "LESSER" not in upper:
        if "VERSION 3" in upper:
            return "GPL-3.0-or-later"
        return "GPL-2.0-or-later"
    if "LESSER GENERAL PUBLIC LICENSE" in upper:
        return "LGPL-3.0-or-later"
    if "MPL 2.0" in upper or "MOZILLA PUBLIC LICENSE 2.0" in upper:
        return "MPL-2.0"
    if "ISC LICENSE" in upper or "ISCL" in upper:
        return "ISC"
    if token == "BSD":
        return "BSD-3-Clause"
    if "PYTHON SOFTWARE FOUNDATION" in upper:
        return "PSF-2.0"
    return token


def classify_license(license_id: str, policy: LicencePolicy) -> LicenceDisposition:
    """Map one SPDX id (or expression) to a gate disposition."""
    norm = _normalize_spdx(license_id)
    if norm in policy.data_licences:
        return LicenceDisposition.DATA
    if norm in policy.deny_linked_runtime or norm.upper() == "UNKNOWN":
        return LicenceDisposition.DENY
    if norm in policy.allow or norm in policy.file_level_copyleft_ok:
        return LicenceDisposition.ALLOW
    if norm in policy.review_required:
        return LicenceDisposition.REVIEW
    # Compound expressions default to review — legal must decompose.
    if " OR " in norm or " AND " in norm or "+" in norm:
        return LicenceDisposition.REVIEW
    return LicenceDisposition.UNKNOWN if norm == "UNKNOWN" else LicenceDisposition.REVIEW


def evaluate_component_licences(
    component: SbomComponent,
    policy: LicencePolicy,
) -> list[ComponentLicenceFinding]:
    if not component.licenses:
        return [
            ComponentLicenceFinding(
                component=component.name,
                version=component.version,
                license_id="UNDECLARED",
                disposition=LicenceDisposition.REVIEW,
                detail="licence not present in SBOM or PyPI metadata — refresh medx_pypi_license_cache.yaml",
            )
        ]
    findings: list[ComponentLicenceFinding] = []
    for lic in component.licenses:
        disp = classify_license(lic, policy)
        detail = ""
        if disp == LicenceDisposition.DATA:
            detail = "data licence — ignored for linked runtime gate"
        findings.append(
            ComponentLicenceFinding(
                component=component.name,
                version=component.version,
                license_id=lic,
                disposition=disp,
                detail=detail,
            )
        )
    return findings


def evaluate_sbom_licences(
    sbom: CycloneDxDocument | Path | str,
    *,
    policy: LicencePolicy | None = None,
    policy_path: Path | None = None,
) -> LicenceEvaluationResult:
    """Evaluate all components; deny stops merge, review surfaces warnings only."""
    doc = sbom if isinstance(sbom, CycloneDxDocument) else load_cyclonedx_document(sbom)
    pol = policy or load_licence_policy(policy_path)
    result = LicenceEvaluationResult()
    for component in doc.components:
        for finding in evaluate_component_licences(component, pol):
            if finding.disposition == LicenceDisposition.DATA:
                continue
            if finding.disposition == LicenceDisposition.UNKNOWN:
                finding = ComponentLicenceFinding(
                    component=finding.component,
                    version=finding.version,
                    license_id=finding.license_id,
                    disposition=LicenceDisposition.REVIEW,
                    detail="unmapped licence id — defaulting to review_required",
                )
            result.findings.append(finding)
    return result


def worst_disposition(findings: Iterable[ComponentLicenceFinding]) -> LicenceDisposition:
    order = {
        LicenceDisposition.DENY: 3,
        LicenceDisposition.REVIEW: 2,
        LicenceDisposition.UNKNOWN: 2,
        LicenceDisposition.ALLOW: 1,
        LicenceDisposition.DATA: 0,
    }
    best = LicenceDisposition.ALLOW
    best_rank = 0
    for f in findings:
        rank = order.get(f.disposition, 2)
        if rank > best_rank:
            best_rank = rank
            best = f.disposition
    return best
