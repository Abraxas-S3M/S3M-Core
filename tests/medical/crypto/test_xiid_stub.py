from __future__ import annotations

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.models import CryptoEnvelope, SyncBundleHeader
from src.medical.crypto.xiid_transport import XiidTransportStub


def _minimal_envelope() -> CryptoEnvelope:
    return CryptoEnvelope(
        suite_id=MedxCryptoSuite.CLASSICAL_V1,
        kem_algorithm="X25519",
        aead_algorithm="AES-256-GCM",
        sig_algorithm="Ed25519",
        recipient_key_id="k1",
        encapsulation=b"\x01" * 32,
        nonce=b"\x02" * 12,
        ciphertext=b"\x03",
        signature=b"\x04" * 64,
        signer_key_id="s1",
        aad_digest="00" * 32,
    )


def test_xiid_stub_send_receive() -> None:
    stub = XiidTransportStub()
    caps = stub.negotiate()
    assert caps.tunnel_profile == "SealedTunnel-stub"
    header = SyncBundleHeader(bundle_id="bundle-1", envelope=_minimal_envelope())
    tid = stub.send_bundle(header, b"payload")
    got_header, payload = stub.receive_bundle(tid)
    assert got_header.bundle_id == "bundle-1"
    assert payload == b"payload"
