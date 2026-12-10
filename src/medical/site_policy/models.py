"""Domain models for MEDX site policy release drafts and activations."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class DraftStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    ACTIVATING = "activating"
    ACTIVE = "active"
    PAUSED = "paused"
    PENDING_RECONCILIATION = "pending_reconciliation"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"


class InFlightMigrationRule(str, Enum):
    CARRY_FORWARD = "carry_forward"
    CARRY_FORWARD_WITH_REVIEW = "carry_forward_with_review"
    REQUIRE_APPROVED_MIGRATION = "require_approved_migration"


@dataclass(frozen=True)
class CapabilityBinding:
    policy_ref: str
    content_digest: str
    policy_content: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "policy_ref": self.policy_ref,
            "content_digest": self.content_digest,
        }


@dataclass
class SiteReleaseReference:
    """Identifies the exact approved policy versions for one site."""

    site_id: str
    release_reference_id: str
    capabilities: Dict[str, CapabilityBinding]
    paused: bool = False
    rolled_back_from: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "site_id": self.site_id,
            "release_reference_id": self.release_reference_id,
            "paused": self.paused,
            "rolled_back_from": self.rolled_back_from,
            "capabilities": {k: v.to_dict() for k, v in self.capabilities.items()},
        }


@dataclass
class PolicyChangeDraft:
    draft_id: str
    site_ids: List[str]
    capability: str
    proposed_content: Dict[str, Any]
    status: DraftStatus
    author_id: str
    created_at: str
    updated_at: str
    content_digest: str
    policy_ref: str
    migration_rule: str
    scheduled_activation_at: Optional[str] = None
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    activation_release_id: Optional[str] = None
    preview_snapshot: Optional[Dict[str, Any]] = None
    dependency_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "draft_id": self.draft_id,
            "site_ids": list(self.site_ids),
            "capability": self.capability,
            "proposed_content": dict(self.proposed_content),
            "status": self.status.value,
            "author_id": self.author_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "content_digest": self.content_digest,
            "policy_ref": self.policy_ref,
            "migration_rule": self.migration_rule,
            "scheduled_activation_at": self.scheduled_activation_at,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "activation_release_id": self.activation_release_id,
            "preview_snapshot": self.preview_snapshot,
            "dependency_notes": list(self.dependency_notes),
        }


@dataclass
class ArtifactPolicyPin:
    """Immutable policy release reference stored on workflow artifacts for replay."""

    artifact_kind: str
    artifact_id: str
    site_id: str
    release_reference_id: str
    capability: str
    policy_ref: str
    policy_version_label: str
    pinned_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "artifact_kind": self.artifact_kind,
            "artifact_id": self.artifact_id,
            "site_id": self.site_id,
            "release_reference_id": self.release_reference_id,
            "capability": self.capability,
            "policy_ref": self.policy_ref,
            "policy_version_label": self.policy_version_label,
            "pinned_at": self.pinned_at,
        }