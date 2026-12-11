"""MEDX key management — local dev keystore and HSM/KMS adapter contract."""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Protocol

from src.medical.crypto.provider import KemKeyPair, SigningKeyPair


class KeyManagementBackend(Protocol):
    """Abstraction over HSM/KMS or local dev persistence."""

    def store_kem_keypair(self, keypair: KemKeyPair) -> None:
        pass

    def store_signing_keypair(self, keypair: SigningKeyPair) -> None:
        pass

    def load_kem_public_key(self, key_id: str) -> bytes:
        pass

    def load_kem_secret_key(self, key_id: str) -> bytes:
        pass

    def load_signing_public_key(self, key_id: str) -> bytes:
        pass

    def load_signing_secret_key(self, key_id: str) -> bytes:
        pass


@dataclass
class LocalDevKeyStore:
    """Filesystem keystore for synthetic MEDX dev/test only — not for PHI production."""

    root_dir: Path

    def __post_init__(self) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        (self.root_dir / "kem").mkdir(exist_ok=True)
        (self.root_dir / "sig").mkdir(exist_ok=True)

    def _kem_path(self, key_id: str) -> Path:
        safe = key_id.replace("/", "_")
        return self.root_dir / "kem" / f"{safe}.json"

    def _sig_path(self, key_id: str) -> Path:
        safe = key_id.replace("/", "_")
        return self.root_dir / "sig" / f"{safe}.json"

    def store_kem_keypair(self, keypair: KemKeyPair) -> None:
        payload = {
            "key_id": keypair.key_id,
            "public_key_hex": keypair.public_key.hex(),
            "secret_key_hex": keypair.secret_key.hex(),
        }
        self._kem_path(keypair.key_id).write_text(json.dumps(payload), encoding="utf-8")

    def store_signing_keypair(self, keypair: SigningKeyPair) -> None:
        payload = {
            "key_id": keypair.key_id,
            "public_key_hex": keypair.public_key.hex(),
            "secret_key_hex": keypair.secret_key.hex(),
        }
        self._sig_path(keypair.key_id).write_text(json.dumps(payload), encoding="utf-8")

    def load_kem_public_key(self, key_id: str) -> bytes:
        data = json.loads(self._kem_path(key_id).read_text(encoding="utf-8"))
        return bytes.fromhex(data["public_key_hex"])

    def load_kem_secret_key(self, key_id: str) -> bytes:
        data = json.loads(self._kem_path(key_id).read_text(encoding="utf-8"))
        return bytes.fromhex(data["secret_key_hex"])

    def load_signing_public_key(self, key_id: str) -> bytes:
        data = json.loads(self._sig_path(key_id).read_text(encoding="utf-8"))
        return bytes.fromhex(data["public_key_hex"])

    def load_signing_secret_key(self, key_id: str) -> bytes:
        data = json.loads(self._sig_path(key_id).read_text(encoding="utf-8"))
        return bytes.fromhex(data["secret_key_hex"])


class HsmKmsAdapterStub:
    """Contract stub for sovereign HSM/KMS — fails closed until wired by operations."""

    def __init__(self, *_args, **_kwargs) -> None:
        self._cache: Dict[str, bytes] = {}

    def store_kem_keypair(self, keypair: KemKeyPair) -> None:
        raise NotImplementedError(
            "HSM/KMS adapter not configured — use LocalDevKeyStore in synthetic dev only"
        )

    def store_signing_keypair(self, keypair: SigningKeyPair) -> None:
        raise NotImplementedError(
            "HSM/KMS adapter not configured — use LocalDevKeyStore in synthetic dev only"
        )

    def load_kem_public_key(self, key_id: str) -> bytes:
        raise NotImplementedError("HSM/KMS load not available in stub")

    def load_kem_secret_key(self, key_id: str) -> bytes:
        raise NotImplementedError("HSM/KMS load not available in stub")

    def load_signing_public_key(self, key_id: str) -> bytes:
        raise NotImplementedError("HSM/KMS load not available in stub")

    def load_signing_secret_key(self, key_id: str) -> bytes:
        raise NotImplementedError("HSM/KMS load not available in stub")


class MedxCryptoKeyRing:
    """In-memory key ring for tests and sealed envelope round-trips."""

    def __init__(self, backend: Optional[KeyManagementBackend] = None) -> None:
        self._backend = backend
        self._kem: Dict[str, KemKeyPair] = {}
        self._sig: Dict[str, SigningKeyPair] = {}

    def register_kem(self, keypair: KemKeyPair) -> None:
        self._kem[keypair.key_id] = keypair
        if self._backend:
            self._backend.store_kem_keypair(keypair)

    def register_signing(self, keypair: SigningKeyPair) -> None:
        self._sig[keypair.key_id] = keypair
        if self._backend:
            self._backend.store_signing_keypair(keypair)

    def kem_public(self, key_id: str) -> bytes:
        if key_id in self._kem:
            return self._kem[key_id].public_key
        if self._backend:
            return self._backend.load_kem_public_key(key_id)
        raise KeyError(key_id)

    def kem_secret(self, key_id: str) -> bytes:
        if key_id in self._kem:
            return self._kem[key_id].secret_key
        if self._backend:
            return self._backend.load_kem_secret_key(key_id)
        raise KeyError(key_id)

    def signing_public(self, key_id: str) -> bytes:
        if key_id in self._sig:
            return self._sig[key_id].public_key
        if self._backend:
            return self._backend.load_signing_public_key(key_id)
        raise KeyError(key_id)

    def signing_secret(self, key_id: str) -> bytes:
        if key_id in self._sig:
            return self._sig[key_id].secret_key
        if self._backend:
            return self._backend.load_signing_secret_key(key_id)
        raise KeyError(key_id)


def synthetic_key_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(6)}"
