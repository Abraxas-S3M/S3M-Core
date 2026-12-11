"""Delivery adapters — in-app live; email/sms/push recorded fakes for synthetic demos."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from uuid import uuid4


@dataclass
class DeliveryResult:
    channel: str
    success: bool
    delivery_id: Optional[str] = None
    error: Optional[str] = None
    recorded: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "channel": self.channel,
            "success": self.success,
            "delivery_id": self.delivery_id,
            "error": self.error,
            "recorded": self.recorded,
        }


class DeliveryAdapter(ABC):
    @abstractmethod
    def send(
        self,
        *,
        patient_id: str,
        subject: str,
        body: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DeliveryResult:
        ...


class InAppDeliveryAdapter(DeliveryAdapter):
    """Stores in-app reminders in memory keyed by patient (synthetic)."""

    def __init__(self) -> None:
        self._inbox: Dict[str, List[Dict[str, Any]]] = {}

    def send(
        self,
        *,
        patient_id: str,
        subject: str,
        body: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DeliveryResult:
        delivery_id = f"inapp-{uuid4().hex[:12]}"
        entry = {
            "delivery_id": delivery_id,
            "patient_id": patient_id,
            "subject": subject,
            "body": body,
            "metadata": dict(metadata or {}),
        }
        self._inbox.setdefault(patient_id, []).append(entry)
        return DeliveryResult(channel="in_app", success=True, delivery_id=delivery_id)

    def list_for_patient(self, patient_id: str) -> List[Dict[str, Any]]:
        return list(self._inbox.get(patient_id, []))

    def clear(self) -> None:
        self._inbox.clear()


class RecordedFakeAdapter(DeliveryAdapter):
    """Records external-channel payloads for offline tests — never sends off-host."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self.recorded: List[Dict[str, Any]] = []

    def send(
        self,
        *,
        patient_id: str,
        subject: str,
        body: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DeliveryResult:
        delivery_id = f"{self.channel}-{uuid4().hex[:12]}"
        self.recorded.append(
            {
                "delivery_id": delivery_id,
                "patient_id": patient_id,
                "subject": subject,
                "body": body,
                "metadata": dict(metadata or {}),
            }
        )
        return DeliveryResult(
            channel=self.channel,
            success=True,
            delivery_id=delivery_id,
            recorded=True,
        )
