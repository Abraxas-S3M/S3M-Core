"""Credential presence checks for Sovereign Nine acquisition (values never logged)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class CredentialCheck:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


@dataclass
class CredentialReport:
    checks: List[CredentialCheck] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return all(c.passed for c in self.checks)

    def to_dict(self) -> Dict[str, Any]:
        return {"ready": self.ready, "checks": [c.to_dict() for c in self.checks]}


def _env_nonempty(*names: str) -> bool:
    for name in names:
        if (os.environ.get(name) or "").strip():
            return True
    return False


def check_r2_credentials() -> CredentialCheck:
    """Accept S3M vault storage variables or legacy R2 training client variables."""
    storage_ok = all(
        _env_nonempty(k)
        for k in (
            "S3M_STORAGE_ACCESS_KEY",
            "S3M_STORAGE_SECRET_KEY",
            "S3M_STORAGE_ENDPOINT",
            "S3M_STORAGE_BUCKET_NAME",
        )
    )
    legacy_ok = all(
        _env_nonempty(k) for k in ("R2_ACCESS_KEY", "R2_SECRET_KEY", "R2_ENDPOINT", "R2_BUCKET")
    )
    _ = _env_nonempty("S3M_R2_ACCESS_KEY_ID", "S3M_R2_SECRET_ACCESS_KEY")
    token_ok = _env_nonempty("S3M_R2_API_TOKEN")

    if storage_ok:
        detail = "S3M_STORAGE_* present for s3m-vault"
        if token_ok:
            detail += "; dedicated S3M_R2_API_TOKEN also set (not used directly — map to STORAGE keys)"
        return CredentialCheck(name="r2_credentials", passed=True, detail=detail)
    if legacy_ok:
        return CredentialCheck(
            name="r2_credentials",
            passed=True,
            detail="R2_* legacy env present (training vault client)",
        )
    missing = []
    if not _env_nonempty("S3M_STORAGE_ACCESS_KEY", "R2_ACCESS_KEY", "S3M_R2_ACCESS_KEY_ID"):
        missing.append("access_key")
    if not _env_nonempty("S3M_STORAGE_SECRET_KEY", "R2_SECRET_KEY", "S3M_R2_SECRET_ACCESS_KEY"):
        missing.append("secret_key")
    if not _env_nonempty("S3M_STORAGE_ENDPOINT", "R2_ENDPOINT"):
        missing.append("endpoint")
    if not _env_nonempty("S3M_STORAGE_BUCKET_NAME", "R2_BUCKET"):
        missing.append("bucket")
    return CredentialCheck(
        name="r2_credentials",
        passed=False,
        detail=f"missing R2/S3M storage credentials: {missing}",
    )


def check_hf_credentials(*, gated_upstream: bool) -> CredentialCheck:
    token = _env_nonempty("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")
    if gated_upstream and not token:
        return CredentialCheck(
            name="huggingface_auth",
            passed=False,
            detail="gated upstream repos cataloged; HF_TOKEN or HUGGING_FACE_HUB_TOKEN required",
        )
    if token:
        return CredentialCheck(name="huggingface_auth", passed=True, detail="Hugging Face token present")
    return CredentialCheck(
        name="huggingface_auth",
        passed=True,
        detail="no HF token (public repos only for preflight)",
    )


def build_credential_report(*, gated_upstream: bool) -> CredentialReport:
    return CredentialReport(
        checks=[
            check_r2_credentials(),
            check_hf_credentials(gated_upstream=gated_upstream),
        ]
    )