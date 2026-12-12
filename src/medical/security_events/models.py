"""OCSF-aligned security event schema (synthetic MEDX — no PHI in exported fields)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class SecurityOutcome(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    UNKNOWN = "unknown"


class SecuritySeverity(str, Enum):
    INFORMATIONAL = "informational"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SecurityEventRecord(BaseModel):
    """Stored and exported security event — patient identifiers are tenant-scoped pseudonyms only."""

    seq: int = Field(ge=0)
    recorded_at: str
    prev_hash: str
    entry_hash: str

    category: str = Field(description="OCSF category name (e.g. iam, application_security)")
    event_class: str = Field(description="OCSF class uid or symbolic name")
    activity: str = Field(description="OCSF activity id or symbolic name")

    actor_id: str = ""
    actor_type: str = "user"
    tenant_id: str = "synthetic-tenant"

    patient_pseudonym: Optional[str] = Field(
        default=None,
        description="HMAC pseudonym — never raw patient id in SIEM payloads",
    )

    outcome: SecurityOutcome = SecurityOutcome.UNKNOWN
    severity: SecuritySeverity = SecuritySeverity.INFORMATIONAL
    source_module: str = Field(min_length=1)

    metadata: Dict[str, Any] = Field(default_factory=dict)

    def to_ocsf_dict(self) -> Dict[str, Any]:
        """JSON object suitable for OCSF JSON and HTTPS SIEM sinks."""
        return {
            "activity_name": self.activity,
            "category_name": self.category,
            "class_name": self.event_class,
            "severity": self.severity.value,
            "status": self.outcome.value,
            "time": self.recorded_at,
            "metadata": {
                "medx_seq": self.seq,
                "medx_chain_hash": self.entry_hash,
                "medx_prev_hash": self.prev_hash,
                "tenant_uid": self.tenant_id,
                "source_module": self.source_module,
                **self.metadata,
            },
            "actor": {"uid": self.actor_id, "type": self.actor_type},
            "unmapped": {
                "patient_pseudonym": self.patient_pseudonym,
            },
        }


class EmitSecurityEventRequest(BaseModel):
    category: str
    event_class: str
    activity: str
    source_module: str
    actor_id: str = ""
    actor_type: str = "user"
    tenant_id: str = "synthetic-tenant"
    patient_ref: Optional[str] = None
    outcome: SecurityOutcome = SecurityOutcome.UNKNOWN
    severity: SecuritySeverity = SecuritySeverity.INFORMATIONAL
    metadata: Dict[str, Any] = Field(default_factory=dict)
