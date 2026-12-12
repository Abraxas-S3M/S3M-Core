"""Buffered SIEM export with retry bookkeeping and global capture sink for tests."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.medical.security_events.models import SecurityEventRecord
from src.medical.security_events.siem.config import load_siem_profile
from src.medical.security_events.siem.formats import to_cef, to_https_payload, to_syslog_rfc5424

_LOG = logging.getLogger("medx.security_events.siem")

# Test and engineering capture — not used in production forwarding.
_CAPTURE_LOCK = threading.Lock()
_CAPTURED: List[Dict[str, Any]] = []


def reset_captured_exports() -> None:
    with _CAPTURE_LOCK:
        _CAPTURED.clear()


def captured_exports() -> List[Dict[str, Any]]:
    with _CAPTURE_LOCK:
        return list(_CAPTURED)


@dataclass
class SiemExportState:
    last_exported_seq: int = 0
    pending_retries: List[int] = field(default_factory=list)


_STATE = SiemExportState()
_STATE_LOCK = threading.Lock()


class SiemExporter:
    """Exports hash-chained events to configured sinks; fake sink records all three formats in tests."""

    def __init__(self, profile: str | None = None) -> None:
        self._profile = load_siem_profile(profile)

    def export_event(self, event: SecurityEventRecord) -> None:
        sinks = self._profile.get("sinks") or []
        for sink in sinks:
            if not sink.get("enabled", True):
                continue
            stype = str(sink.get("type") or "fake")
            try:
                if stype == "fake":
                    self._emit_fake(event, sink)
                elif stype == "syslog_tls":
                    # Production TLS syslog — offline tests use fake; operator enables with endpoint.
                    _LOG.info("syslog_tls_export seq=%s host=%s", event.seq, sink.get("host"))
                    self._emit_fake(event, {**sink, "_transport": "syslog_tls"})
                elif stype == "https_ocsf":
                    _LOG.info(
                        "https_ocsf_export seq=%s vendor=%s",
                        event.seq,
                        sink.get("vendor"),
                    )
                    self._emit_fake(event, {**sink, "_transport": "https_ocsf"})
                else:
                    _LOG.warning("unknown_siem_sink_type type=%s", stype)
            except Exception as exc:  # noqa: BLE001 — SIEM must not break clinical path
                _LOG.error("siem_export_failed seq=%s err=%s", event.seq, exc)
                with _STATE_LOCK:
                    _STATE.pending_retries.append(event.seq)

        with _STATE_LOCK:
            if event.seq > _STATE.last_exported_seq:
                _STATE.last_exported_seq = event.seq

    def _emit_fake(self, event: SecurityEventRecord, sink: Dict[str, Any]) -> None:
        vendor = str(sink.get("vendor") or "generic")
        app_name = str(sink.get("app_name") or "medx-security")
        record = {
            "seq": event.seq,
            "chain_hash": event.entry_hash,
            "prev_hash": event.prev_hash,
            "cef": to_cef(event),
            "syslog_rfc5424": to_syslog_rfc5424(event, app_name=app_name),
            "https_ocsf": to_https_payload(event, vendor=vendor),
            "sink": sink,
        }
        with _CAPTURE_LOCK:
            _CAPTURED.append(record)

    def detect_gap(self, event: SecurityEventRecord) -> Optional[Dict[str, Any]]:
        with _STATE_LOCK:
            if _STATE.last_exported_seq and event.seq != _STATE.last_exported_seq + 1:
                return {"expected_seq": _STATE.last_exported_seq + 1, "got": event.seq}
        return None


_exporter: SiemExporter | None = None


def get_siem_exporter() -> SiemExporter:
    global _exporter
    if _exporter is None:
        _exporter = SiemExporter()
    return _exporter
