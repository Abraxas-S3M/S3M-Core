"""Append-only audit trail for external model egress — no prompt bodies in events."""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class EgressAuditEvent:
    """Records who called which external host; bodies stay out of the log."""

    event_type: str
    provider_id: str
    destination_host: str
    tenant_id: str
    model: str
    data_class: str
    outcome: str
    recorded_at: str
    detail: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        return {k: v for k, v in payload.items() if v is not None}


class EgressAuditLog:
    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path or Path("data/medical/model_gateway_egress_audit.jsonl")
        self._lock = threading.Lock()
        self._memory: List[Dict[str, Any]] = []

    @property
    def memory_events(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._memory)

    def record(self, event: EgressAuditEvent) -> None:
        row = event.to_dict()
        with self._lock:
            self._memory.append(row)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False))
                handle.write("\n")

    @staticmethod
    def now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()