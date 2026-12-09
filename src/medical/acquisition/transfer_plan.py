"""Resumable transfer plan documents — operator-executed; not auto-run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from src.medical.constants import PREFIX_MANIFESTS, PREFIX_QUARANTINE
from src.medical.registry import ModelRegistryEntry


@dataclass
class TransferStep:
    order: int
    action: str
    destination_prefix: str
    requires_license: bool
    resumable: bool
    sha256_verify: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "order": self.order,
            "action": self.action,
            "destination_prefix": self.destination_prefix,
            "requires_license": self.requires_license,
            "resumable": self.resumable,
            "sha256_verify": self.sha256_verify,
        }


@dataclass
class TransferPlan:
    model_id: str
    upstream_repo: str
    steps: List[TransferStep] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "upstream_repo": self.upstream_repo,
            "steps": [s.to_dict() for s in self.steps],
            "automated_execution": False,
        }


def build_transfer_plan(entry: ModelRegistryEntry) -> TransferPlan:
    if entry.existing_r2_prefix:
        return TransferPlan(
            model_id=entry.model_id,
            upstream_repo=entry.upstream_repo,
            steps=[
                TransferStep(
                    order=1,
                    action="reference_existing_quarantine",
                    destination_prefix=entry.existing_r2_prefix,
                    requires_license=False,
                    resumable=False,
                    sha256_verify=True,
                )
            ],
        )
    dest = entry.r2_prefix or f"{PREFIX_QUARANTINE}{entry.model_id}/"
    return TransferPlan(
        model_id=entry.model_id,
        upstream_repo=entry.upstream_repo,
        steps=[
            TransferStep(
                order=1,
                action="accept_license_and_pin_revision",
                destination_prefix=PREFIX_MANIFESTS,
                requires_license=entry.gated_access,
                resumable=False,
                sha256_verify=False,
            ),
            TransferStep(
                order=2,
                action="resumable_upload_quarantine_original",
                destination_prefix=dest,
                requires_license=entry.gated_access,
                resumable=True,
                sha256_verify=True,
            ),
            TransferStep(
                order=3,
                action="security_scan_before_promotion",
                destination_prefix=dest,
                requires_license=False,
                resumable=False,
                sha256_verify=True,
            ),
        ],
    )