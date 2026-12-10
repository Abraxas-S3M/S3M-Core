"""Validated hospital launch context — all fields server-derived after EHR launch handshake."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class VerifiedLaunchContext:
    """SMART EHR-launch context subset bound to Prompt 43 mapping and Prompt 45 grants."""

    launch_id: str
    iss: str
    site_id: str
    tenant_id: str
    trusted_source_id: str
    clinician_id: str
    patient_upstream_id: str
    patient_id: str
    mapping_id: str
    encounter_id: str
    encounter_display: str
    unresolved_finding_id: Optional[str]
    amended_report_upstream_id: Optional[str]


@dataclass(frozen=True)
class HospitalSession:
    session_id: str
    context: VerifiedLaunchContext
    expires_at: str
    auth_source: str = "medx_hospital_launch"