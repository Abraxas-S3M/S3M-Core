"""Acquisition admission states — separate from Cortex inference activation."""

from __future__ import annotations

from enum import Enum


class AcquisitionAdmissionState(str, Enum):
    """Lifecycle for vault quarantine; inference remains blocked until READY_FOR_INFERENCE."""

    READY_FOR_ACQUISITION = "READY_FOR_ACQUISITION"
    TRANSFER_IN_PROGRESS = "TRANSFER_IN_PROGRESS"
    TRANSFER_COMPLETE = "TRANSFER_COMPLETE"
    INTEGRITY_VERIFIED = "INTEGRITY_VERIFIED"
    SECURITY_APPROVED = "SECURITY_APPROVED"
    READY_FOR_INFERENCE = "READY_FOR_INFERENCE"
    BLOCKED = "BLOCKED"