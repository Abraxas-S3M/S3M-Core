"""In-process simulated hospital endpoint — no live network (synthetic rehearsal only)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class ReceiverMode(str, Enum):
    ACCEPT = "accept"
    REJECT = "reject"
    TIMEOUT = "timeout"
    DOWNTIME = "downtime"
    ACCEPT_APPLY_UNKNOWN = "accept_apply_unknown"
    ACCEPT_APPLY_CONFIRMED = "accept_apply_confirmed"


@dataclass
class SimulatedHospitalReceiver:
    """
    Stand-in for `future_hospital_endpoint` in staging YAML.
    Distinguishes transport acceptance from downstream chart application.
    """

    contract_id: str
    mode: ReceiverMode = ReceiverMode.ACCEPT
    max_body_bytes: int = 65536
    _messages: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def post_summary(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        if len(encoded) > self.max_body_bytes:
            return {
                "transport": "rejected",
                "code": "payload_too_large",
                "detail": f"body {len(encoded)} exceeds {self.max_body_bytes}",
            }
        if self.mode == ReceiverMode.DOWNTIME:
            return {"transport": "unavailable", "code": "receiver_down"}
        if self.mode == ReceiverMode.TIMEOUT:
            return {"transport": "timeout", "code": "transport_timeout"}
        if self.mode == ReceiverMode.REJECT:
            return {"transport": "rejected", "code": "summary_rejected", "detail": "simulated clinical rejection"}

        message_id = str(uuid.uuid4())
        record = {
            "message_id": message_id,
            "payload_digest": payload.get("_digest"),
            "apply_status": "pending",
        }
        if self.mode == ReceiverMode.ACCEPT_APPLY_CONFIRMED:
            record["apply_status"] = "applied"
        elif self.mode == ReceiverMode.ACCEPT_APPLY_UNKNOWN:
            record["apply_status"] = "unknown"
        self._messages[message_id] = record
        return {
            "transport": "accepted",
            "receiver_message_id": message_id,
            "contract_id": self.contract_id,
        }

    def query_apply_status(self, receiver_message_id: str) -> Dict[str, Any]:
        row = self._messages.get(receiver_message_id)
        if row is None:
            return {"apply": "unknown", "detail": "message not found"}
        status = str(row.get("apply_status") or "unknown")
        if status == "applied":
            return {"apply": "confirmed", "receiver_message_id": receiver_message_id}
        if status == "pending":
            return {"apply": "unknown", "receiver_message_id": receiver_message_id, "detail": "apply pending"}
        return {"apply": status, "receiver_message_id": receiver_message_id}