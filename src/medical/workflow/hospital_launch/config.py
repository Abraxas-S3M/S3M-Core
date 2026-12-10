"""Load Prompt 43 source mapping and Prompt 45 launch grants — fail closed on missing files in production rehearsal."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from src.medical.workflow.hospital_launch.constants import DEFAULT_FHIR_ISS

_REPO = Path(__file__).resolve().parents[4]
_DEFAULT_MAPPING = _REPO / "configs" / "medical" / "medx_hospital_source_patient_mapping_v1.yaml"
_DEFAULT_GRANTS = _REPO / "configs" / "medical" / "medx_hospital_launch_grants_v1.yaml"
_DEFAULT_IDP = _REPO / "configs" / "medical" / "medx_hospital_idp_users.json"


@dataclass(frozen=True)
class SourcePatientMapping:
    mapping_id: str
    tenant_id: str
    site_id: str
    trusted_source_id: str
    source_adapter_id: str
    source_namespace: str
    resource_type: str
    upstream_id: str
    patient_id: str


@dataclass(frozen=True)
class LaunchEncounter:
    encounter_id: str
    site_id: str
    patient_upstream_id: str
    display: str
    default_unresolved_finding_id: Optional[str]
    amended_report_upstream_id: Optional[str]


@dataclass(frozen=True)
class ClinicianGrant:
    clinician_id: str
    display_name: str
    site_ids: Tuple[str, ...]
    capabilities: Tuple[str, ...]
    patient_grants: Tuple[str, ...]
    source_grants: Tuple[str, ...]
    revoked: bool


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def load_source_patient_mappings(path: Optional[str] = None) -> Tuple[SourcePatientMapping, ...]:
    raw = _load_yaml(Path(path) if path else _DEFAULT_MAPPING)
    out: List[SourcePatientMapping] = []
    for item in raw.get("mappings") or []:
        if not isinstance(item, dict):
            continue
        out.append(
            SourcePatientMapping(
                mapping_id=str(item.get("mapping_id") or ""),
                tenant_id=str(item.get("tenant_id") or "").strip(),
                site_id=str(item.get("site_id") or "").strip(),
                trusted_source_id=str(item.get("trusted_source_id") or "").strip(),
                source_adapter_id=str(item.get("source_adapter_id") or "").strip(),
                source_namespace=str(item.get("source_namespace") or "").strip(),
                resource_type=str(item.get("resource_type") or "Patient").strip(),
                upstream_id=str(item.get("upstream_id") or "").strip(),
                patient_id=str(item.get("patient_id") or "").strip(),
            )
        )
    return tuple(out)


@lru_cache(maxsize=1)
def load_launch_grants(path: Optional[str] = None) -> Dict[str, Any]:
    return _load_yaml(Path(path) if path else _DEFAULT_GRANTS)


def resolve_issuer(iss: str) -> Optional[Dict[str, Any]]:
    normalized = (iss or "").strip().rstrip("/")
    for row in load_launch_grants().get("issuers") or []:
        if not isinstance(row, dict):
            continue
        cfg_iss = str(row.get("fhir_iss") or "").strip().rstrip("/")
        if cfg_iss and cfg_iss == normalized:
            return row
    if normalized == DEFAULT_FHIR_ISS.rstrip("/"):
        issuers = load_launch_grants().get("issuers") or []
        if issuers and isinstance(issuers[0], dict):
            return issuers[0]
    return None


def load_clinician_grants() -> Dict[str, ClinicianGrant]:
    raw = load_launch_grants().get("clinicians") or {}
    out: Dict[str, ClinicianGrant] = {}
    if not isinstance(raw, dict):
        return out
    for cid, item in raw.items():
        if not isinstance(item, dict):
            continue
        out[str(cid).strip()] = ClinicianGrant(
            clinician_id=str(cid).strip(),
            display_name=str(item.get("display_name") or cid),
            site_ids=tuple(str(s).strip() for s in (item.get("site_ids") or []) if str(s).strip()),
            capabilities=tuple(str(c).strip() for c in (item.get("capabilities") or []) if str(c).strip()),
            patient_grants=tuple(str(p).strip() for p in (item.get("patient_grants") or []) if str(p).strip()),
            source_grants=tuple(str(s).strip() for s in (item.get("source_grants") or []) if str(s).strip()),
            revoked=bool(item.get("revoked")),
        )
    return out


def load_encounters() -> Dict[str, LaunchEncounter]:
    out: Dict[str, LaunchEncounter] = {}
    for item in load_launch_grants().get("encounters") or []:
        if not isinstance(item, dict):
            continue
        eid = str(item.get("encounter_id") or "").strip()
        if not eid:
            continue
        finding = item.get("default_unresolved_finding_id")
        out[eid] = LaunchEncounter(
            encounter_id=eid,
            site_id=str(item.get("site_id") or "").strip(),
            patient_upstream_id=str(item.get("patient_upstream_id") or "").strip(),
            display=str(item.get("display") or eid),
            default_unresolved_finding_id=str(finding).strip() if finding not in (None, "null", "") else None,
            amended_report_upstream_id=(
                str(item["amended_report_upstream_id"]).strip()
                if item.get("amended_report_upstream_id") not in (None, "null", "")
                else None
            ),
        )
    return out


def lookup_patient_mapping(
    *,
    site_id: str,
    trusted_source_id: str,
    upstream_patient_id: str,
) -> Optional[SourcePatientMapping]:
    for row in load_source_patient_mappings():
        if row.site_id != site_id:
            continue
        if row.trusted_source_id != trusted_source_id:
            continue
        if row.upstream_id != upstream_patient_id:
            continue
        if row.resource_type != "Patient":
            continue
        return row
    return None


def ehr_launch_settings() -> Dict[str, Any]:
    return dict(load_launch_grants().get("ehr_launch") or {})


@lru_cache(maxsize=1)
def load_idp_users(path: Optional[str] = None) -> Dict[str, dict]:
    import json

    p = Path(path) if path else _DEFAULT_IDP
    if not p.is_file():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}