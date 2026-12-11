"""XiiD zero-trust transport integration contract stub (SealedTunnel owned by XiiD).

MEDX never re-implements SealedTunnel/STLink; this module records the handshake
fields expected when syncing crypto-agile bundles across an XiiD boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from src.medical.crypto.models import SyncBundleHeader


@dataclass(frozen=True)
class XiidTransportCapabilities:
    """Advertised algorithms on the far side of an XiiD connector."""

    minimum_suite: str
    supports_hybrid_pq: bool
    tunnel_profile: str = "SealedTunnel-stub"


class XiidTransportClient(Protocol):
    """Contract for MX-29 sync — implementation supplied by XiiD integration layer."""

    def negotiate(self) -> XiidTransportCapabilities:
        pass

    def send_bundle(self, header: SyncBundleHeader, payload_ciphertext: bytes) -> str:
        pass

    def receive_bundle(self, transfer_id: str) -> tuple[SyncBundleHeader, bytes]:
        pass


@dataclass
class XiidTransportStub:
    """In-memory stub for unit tests — no network I/O."""

    capabilities: XiidTransportCapabilities
    _outbox: dict[str, tuple[SyncBundleHeader, bytes]]

    def __init__(self, capabilities: Optional[XiidTransportCapabilities] = None) -> None:
        self.capabilities = capabilities or XiidTransportCapabilities(
            minimum_suite="medx-classical-v1",
            supports_hybrid_pq=False,
        )
        self._outbox = {}

    def negotiate(self) -> XiidTransportCapabilities:
        return self.capabilities

    def send_bundle(self, header: SyncBundleHeader, payload_ciphertext: bytes) -> str:
        transfer_id = header.bundle_id
        self._outbox[transfer_id] = (header, payload_ciphertext)
        return transfer_id

    def receive_bundle(self, transfer_id: str) -> tuple[SyncBundleHeader, bytes]:
        return self._outbox[transfer_id]
