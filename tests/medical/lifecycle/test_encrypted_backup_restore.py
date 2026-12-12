"""MX-44 — encrypted backup, manifest, and restore drill."""

from __future__ import annotations

from pathlib import Path

from src.medical.crypto.service import MedxCryptoService
from src.medical.lifecycle.backup import (
    backup_key_ring_for_tests,
    create_encrypted_backup,
    restore_encrypted_backup,
    run_restore_drill,
)


def test_encrypted_round_trip_and_drill(tmp_path: Path) -> None:
    ring = backup_key_ring_for_tests()
    crypto = MedxCryptoService(ring)
    kem_id = ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = ring._test_sig_id  # type: ignore[attr-defined]
    store = tmp_path / "store"
    store.mkdir()
    (store / "synthetic.dat").write_text("SYNTHETIC_BACKUP_PAYLOAD", encoding="utf-8")

    archive = tmp_path / "bak.medxenc"
    created = create_encrypted_backup(
        store,
        archive,
        crypto=crypto,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
    )
    assert created["manifest"]["encrypted"] is True

    restored = tmp_path / "restored"
    out = restore_encrypted_backup(restored, archive, crypto=crypto)
    assert out["manifest_verified"] is True
    assert (restored / "synthetic.dat").read_text(encoding="utf-8") == "SYNTHETIC_BACKUP_PAYLOAD"

    drill = run_restore_drill(
        store,
        tmp_path / "drill",
        crypto=crypto,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
    )
    assert drill.encrypted is True
    assert drill.recovery_time_seconds >= 0
