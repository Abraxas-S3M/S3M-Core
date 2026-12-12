"""CEF, RFC 5424 syslog, and OCSF JSON shapes for customer SIEM receivers."""

from __future__ import annotations

import json
from typing import Any, Dict

from src.medical.security_events.models import SecurityEventRecord


def to_cef(event: SecurityEventRecord) -> str:
    """ArcSight CEF header + extension fields (no PHI)."""
    severity_map = {
        "informational": 1,
        "low": 3,
        "medium": 5,
        "high": 8,
        "critical": 10,
    }
    sev = severity_map.get(event.severity.value, 5)
    ext = (
        f"cs1={event.tenant_id} cs1Label=Tenant "
        f"cs2={event.source_module} cs2Label=Source "
        f"cs3={event.seq} cs3Label=Sequence "
        f"cn1={sev} cn1Label=Severity "
        f"msg={event.activity} outcome={event.outcome.value} "
        f"externalId={event.entry_hash}"
    )
    return (
        f"CEF:0|Abraxas|MEDX|1.0|{event.event_class}|{event.activity}|{sev}|{ext}"
    )


def to_syslog_rfc5424(event: SecurityEventRecord, *, app_name: str = "medx-security") -> str:
    """Structured syslog JSON payload in MSG (RFC 5424)."""
    pri = 134  # local0.info default
    version = 1
    timestamp = event.recorded_at.replace("T", " ").replace("+00:00", "Z")
    hostname = "medx"
    procid = str(event.seq)
    msgid = event.event_class
    structured = "-"
    payload = json.dumps(event.to_ocsf_dict(), separators=(",", ":"), default=str)
    return (
        f"<{pri}>{version} {timestamp} {hostname} {app_name} {procid} {msgid} {structured} {payload}"
    )


def to_https_payload(event: SecurityEventRecord, vendor: str) -> Dict[str, Any]:
    """Vendor-specific HTTPS body around OCSF JSON."""
    ocsf = event.to_ocsf_dict()
    if vendor == "splunk_hec":
        return {"event": ocsf, "sourcetype": "medx:security:ocsf", "index": "medx_security"}
    if vendor == "elastic_ecs":
        return {"@timestamp": event.recorded_at, "event": ocsf, "labels": {"seq": event.seq}}
    if vendor == "sentinel":
        return {"records": [{"time": event.recorded_at, "MEDXSecurityEvent": ocsf}]}
    return ocsf
