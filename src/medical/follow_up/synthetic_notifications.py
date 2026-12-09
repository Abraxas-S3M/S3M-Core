"""In-memory demo notifications for synthetic MEDX follow-up workflow only."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Dict, List


@dataclass
class SyntheticNotification:
    notification_id: str
    recipient_id: str
    kind: str
    payload: Dict[str, Any]


class SyntheticNotificationBus:
    """Demo-only notification sink; not wired to external comms."""

    def __init__(self) -> None:
        self._items: List[SyntheticNotification] = []
        self._lock = Lock()
        self._seq = 0

    def publish(self, recipient_id: str, kind: str, payload: Dict[str, Any]) -> str:
        with self._lock:
            self._seq += 1
            nid = f"syn-notif-{self._seq:06d}"
            self._items.append(SyntheticNotification(nid, recipient_id, kind, dict(payload)))
            return nid

    def list_for(self, recipient_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "notification_id": n.notification_id,
                    "recipient_id": n.recipient_id,
                    "kind": n.kind,
                    "payload": dict(n.payload),
                }
                for n in self._items
                if n.recipient_id == recipient_id
            ]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()