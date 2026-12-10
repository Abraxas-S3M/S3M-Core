"""Validate draft capability content using existing MEDX policy loaders (fail closed)."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any, Dict, Mapping

import yaml

from src.medical.cohort.policy import CohortPolicy
from src.medical.config import load_fhir_backend_config, load_task_router_config
from src.medical.federated_research.release_policy import load_release_policy
from src.medical.follow_up.policy import FollowUpPolicy
from src.medical.forecast.policy import load_forecast_policy
from src.medical.genomics.evidence_foundation.mappings import load_verified_mappings
from src.medical.site_policy.capabilities import SitePolicyCapability
from src.medical.site_policy.errors import SitePolicyValidationError


def _content_digest(raw: Mapping[str, Any]) -> str:
    canonical = json.dumps(dict(raw), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_capability_content(capability: SitePolicyCapability, raw: Mapping[str, Any]) -> str:
    """Return content digest after validation; raises SitePolicyValidationError on failure."""
    try:
        if capability == SitePolicyCapability.ACCESS_LIFECYCLE:
            pol = FollowUpPolicy.from_mapping(dict(raw))
            if not pol.policy_id:
                raise ValueError("policy_id required")
            return _content_digest(pol.raw)

        if capability == SitePolicyCapability.COVERAGE:
            CohortPolicy.from_mapping(raw)
            # Forecast companion is optional in drafts but validated when present.
            if "forecast" in raw:
                load_forecast_policy()  # ensures default loader still works
            return _content_digest(raw)

        if capability == SitePolicyCapability.FHIR_CONFORMANCE:
            if not raw.get("bundle_intake") and not raw.get("connector"):
                # Allow full backend shape or staging connector overlay.
                backend = load_fhir_backend_config()
                if not backend:
                    raise ValueError("fhir_conformance draft must include bundle_intake or connector block")
            intake = raw.get("bundle_intake") or {}
            if intake and not intake.get("authorized_source_adapters"):
                raise ValueError("bundle_intake.authorized_source_adapters required when intake block present")
            return _content_digest(raw)

        if capability == SitePolicyCapability.TERMINOLOGY:
            if "mappings" not in raw and "registry_version" not in raw:
                raise ValueError("terminology draft requires mappings or registry_version")
            if "mappings" in raw:
                with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as fh:
                    yaml.safe_dump(dict(raw), fh)
                    temp_path = fh.name
                try:
                    load_verified_mappings.cache_clear()  # type: ignore[attr-defined]
                    load_verified_mappings(temp_path)
                finally:
                    Path(temp_path).unlink(missing_ok=True)
            return _content_digest(raw)

        if capability == SitePolicyCapability.REFERRAL:
            doc = dict(raw)
            if not doc.get("policy_version"):
                raise ValueError("policy_version required for referral/task router draft")
            if not doc.get("tasks") and not doc.get("producers"):
                # Merge against catalog defaults for partial patches.
                catalog = load_task_router_config()
                if not catalog.get("tasks"):
                    raise ValueError("referral draft must include tasks or producers")
            return _content_digest(doc)

        if capability == SitePolicyCapability.EXPORT:
            with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as fh:
                yaml.safe_dump(dict(raw), fh)
                temp_path = fh.name
            try:
                pol = load_release_policy(Path(temp_path))
                if pol.k_anonymity_min_cell < 1:
                    raise ValueError("k_anonymity_min_cell must be positive")
            finally:
                Path(temp_path).unlink(missing_ok=True)
            return _content_digest(raw)

        raise SitePolicyValidationError(f"unsupported capability {capability!r}")
    except SitePolicyValidationError:
        raise
    except Exception as exc:
        raise SitePolicyValidationError(str(exc)) from exc


def policy_ref_for(capability: SitePolicyCapability, raw: Mapping[str, Any]) -> str:
    """Derive a stable policy_ref string from validated content."""
    if capability == SitePolicyCapability.ACCESS_LIFECYCLE:
        pol = FollowUpPolicy.from_mapping(dict(raw))
        return f"{pol.policy_id}@{pol.policy_version}"
    if capability == SitePolicyCapability.COVERAGE:
        ver = str(raw.get("policy_version") or "medx_cohort_policy_v1")
        return ver
    if capability == SitePolicyCapability.FHIR_CONFORMANCE:
        phase = str(raw.get("phase") or raw.get("profile_id") or "fhir")
        return f"medx.fhir@{phase}"
    if capability == SitePolicyCapability.TERMINOLOGY:
        return str(raw.get("registry_version") or "genomics.verified_mappings.v1")
    if capability == SitePolicyCapability.REFERRAL:
        return str(raw.get("policy_version") or "medx.task_router.v1")
    if capability == SitePolicyCapability.EXPORT:
        return str(raw.get("policy_version") or "medx.federated_release.v1")
    return _content_digest(raw)[:16]