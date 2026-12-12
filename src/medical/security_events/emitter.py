"""Emit security events — persist, hash-chain, and forward to SIEM."""

from __future__ import annotations

import logging
from functools import lru_cache

from src.medical.security_events.models import EmitSecurityEventRequest, SecurityEventRecord
from src.medical.security_events.siem.exporter import get_siem_exporter
from src.medical.security_events.store import SecurityEventStore, get_security_event_store

_LOG = logging.getLogger("medx.security_events")


def emit_security_event(request: EmitSecurityEventRequest) -> SecurityEventRecord:
    store = get_security_event_store()
    record = store.append(request)
    exporter = get_siem_exporter()
    gap = exporter.detect_gap(record)
    if gap:
        _LOG.warning("siem_sequence_gap %s", gap)
    exporter.export_event(record)
    return record


@lru_cache(maxsize=1)
def default_store() -> SecurityEventStore:
    return get_security_event_store()
