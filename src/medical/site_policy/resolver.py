"""Resolve effective site policy for new work vs pinned artifacts (replay-safe)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.medical.site_policy.baseline import load_baseline_capability_content
from src.medical.site_policy.capabilities import SitePolicyCapability
from src.medical.site_policy.errors import SitePolicyReplayGuardError
from src.medical.site_policy.models import SiteReleaseReference
from src.medical.site_policy.repository import SitePolicyReleaseRepository


class SitePolicyResolver:
    def __init__(self, repository: SitePolicyReleaseRepository) -> None:
        self._repo = repository

    def active_release(self, site_id: str) -> Optional[SiteReleaseReference]:
        return self._repo.get_active_release(site_id)

    def capability_binding(self, site_id: str, capability: SitePolicyCapability) -> Optional[Dict[str, Any]]:
        release = self.active_release(site_id)
        if release is None or release.paused:
            return None
        binding = release.capabilities.get(capability.value)
        if binding is None:
            return None
        content = binding.policy_content or load_baseline_capability_content(capability)
        return {
            "site_id": site_id,
            "release_reference_id": release.release_reference_id,
            "policy_ref": binding.policy_ref,
            "content_digest": binding.content_digest,
            "policy_content": content,
        }

    def assert_replay_uses_pinned_policy(
        self,
        *,
        checkpoint_id: str,
        live_release_reference_id: str,
    ) -> Dict[str, Any]:
        """Fail closed when historical replay would observe a newer site release."""
        pinned = self._repo.get_replay_checkpoint_policy(checkpoint_id)
        if pinned is None:
            return {"checkpoint_id": checkpoint_id, "pinned": False}
        pinned_ref = str(pinned.get("release_reference_id") or "")
        if pinned_ref and pinned_ref != live_release_reference_id:
            raise SitePolicyReplayGuardError(
                f"replay checkpoint {checkpoint_id} pinned to {pinned_ref}, "
                f"refusing live release {live_release_reference_id}"
            )
        return {"checkpoint_id": checkpoint_id, "pinned": True, "release_reference_id": pinned_ref}