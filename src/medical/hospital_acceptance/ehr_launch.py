"""Simulated EHR SMART launch — validates encounter against sending site contract."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.hospital_acceptance.site_contract import SiteContract


def simulate_ehr_launch(
    contract: SiteContract,
    *,
    encounter_type: str,
    launch_token: str,
    upstream_patient_id: str,
) -> Dict[str, Any]:
    """Mission: ensure MEDX opens only from authorized launcher + encounter context."""
    launch_cfg = contract.raw.get("ehr_launch") or {}
    required_site = str(launch_cfg.get("launch_site_id") or contract.site_id)
    required_encounter = str(launch_cfg.get("required_encounter_type") or "")
    errors = []
    if contract.site_id != required_site:
        errors.append("launch_site_mismatch")
    if required_encounter and encounter_type != required_encounter:
        errors.append("encounter_type_mismatch")
    if upstream_patient_id != contract.upstream_patient_id:
        errors.append("upstream_patient_mismatch")
    if not launch_token.strip():
        errors.append("missing_launch_token")
    return {
        "launcher": str(launch_cfg.get("launcher") or "simulated_smart_ehr_v1"),
        "site_id": contract.site_id,
        "tenant_id": contract.tenant_id,
        "encounter_type": encounter_type,
        "internal_patient_id": contract.internal_patient_id,
        "authorized": len(errors) == 0,
        "errors": errors,
        "launch_context_id": f"ehr-launch-{contract.site_id}-{encounter_type}",
    }