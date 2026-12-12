"""Customer-managed key backends — AWS KMS, Azure KV, Vault transit, PKCS#11 (optional SDKs)."""

from __future__ import annotations

import base64
import json
import os
import secrets
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.medical.crypto.config import TenantKeyRef, get_medx_crypto_config
from src.medical.platform_hooks import append_audit

_WRAP_INFO = b"MEDX-CMK-WRAP-v1"


class CustomerManagedKeyBackend(Protocol):
    """Wrap/unwrap data encryption keys — KEK material never exported to application memory."""

    def wrap_data_key(self, key_id: str, plaintext_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        ...

    def unwrap_data_key(self, key_id: str, wrapped_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        ...

    def rotate_kek(self, key_id: str) -> str:
        """Return new kek_version label after rotation."""
        ...


def _aes_wrap_local(kek: bytes, dek: bytes, aad: bytes) -> bytes:
    # Synthetic stand-in for KMS wrap — tests and fake_kms only; not FIPS-validated CMK.
    if len(kek) != 32:
        kek = AESGCM.generate_key(bit_length=256) if len(kek) < 32 else kek[:32]
    nonce = secrets.token_bytes(12)
    ct = AESGCM(kek).encrypt(nonce, dek, aad)
    return nonce + ct


def _aes_unwrap_local(kek: bytes, wrapped: bytes, aad: bytes) -> bytes:
    if len(kek) < 32:
        raise ValueError("invalid local wrap kek")
    kek = kek[:32]
    nonce, ct = wrapped[:12], wrapped[12:]
    return AESGCM(kek).decrypt(nonce, ct, aad)


@dataclass
class FakeKmsBackend:
    """In-process fake KMS for pytest — simulates wrap/unwrap without network."""

    kek_material: bytes

    def __init__(self, kek_material: Optional[bytes] = None) -> None:
        material = kek_material or secrets.token_bytes(32)
        self.kek_material = material
        self._version = "1"
        self._versions: Dict[str, bytes] = {"1": material}

    def _kek_for_context(self, context: Mapping[str, str]) -> bytes:
        version = str(context.get("kek_version") or self._version)
        if version not in self._versions:
            raise KeyError(f"unknown kek_version {version!r} in fake KMS")
        return self._versions[version]

    def wrap_data_key(self, key_id: str, plaintext_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        aad = _context_aad(key_id, context)
        try:
            wrapped = _aes_wrap_local(self._kek_for_context(context), plaintext_dek, aad)
            append_audit(
                "crypto",
                "cmk_wrap_success",
                {"key_id": key_id, "kek_version": self._version, **dict(context)},
            )
            return wrapped
        except Exception as exc:
            append_audit(
                "crypto",
                "cmk_wrap_failure",
                {"key_id": key_id, "error": str(exc), **dict(context)},
            )
            raise

    def unwrap_data_key(self, key_id: str, wrapped_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        aad = _context_aad(key_id, context)
        try:
            dek = _aes_unwrap_local(self._kek_for_context(context), wrapped_dek, aad)
            append_audit(
                "crypto",
                "cmk_unwrap_success",
                {"key_id": key_id, "kek_version": self._version, **dict(context)},
            )
            return dek
        except Exception as exc:
            append_audit(
                "crypto",
                "cmk_unwrap_failure",
                {"key_id": key_id, "error": str(exc), **dict(context)},
            )
            raise

    def rotate_kek(self, key_id: str) -> str:
        prior = self._version
        self._version = str(int(self._version) + 1)
        self.kek_material = secrets.token_bytes(32)
        self._versions[self._version] = self.kek_material
        append_audit(
            "crypto",
            "cmk_rotate",
            {"key_id": key_id, "prior_kek_version": prior, "kek_version": self._version},
        )
        return self._version


class AwsKmsBackend:
    """AWS KMS / GovCloud — boto3 loaded lazily; requires ambient IAM credentials."""

    def __init__(self, *, region: str, endpoint_url: Optional[str] = None) -> None:
        self.region = region
        self.endpoint_url = endpoint_url

    def _client(self):
        try:
            import boto3
        except ImportError as exc:
            raise ImportError("AWS KMS backend requires optional boto3") from exc
        return boto3.client("kms", region_name=self.region, endpoint_url=self.endpoint_url)

    def wrap_data_key(self, key_id: str, plaintext_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        client = self._client()
        try:
            resp = client.encrypt(
                KeyId=key_id,
                Plaintext=plaintext_dek,
                EncryptionContext=dict(context),
            )
            blob = resp["CiphertextBlob"]
            append_audit("crypto", "cmk_wrap_success", {"backend": "aws_kms", "key_id": key_id, **dict(context)})
            return bytes(blob)
        except Exception as exc:
            append_audit(
                "crypto",
                "cmk_wrap_failure",
                {"backend": "aws_kms", "key_id": key_id, "error": str(exc)},
            )
            raise

    def unwrap_data_key(self, key_id: str, wrapped_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        client = self._client()
        try:
            resp = client.decrypt(CiphertextBlob=wrapped_dek, EncryptionContext=dict(context))
            append_audit("crypto", "cmk_unwrap_success", {"backend": "aws_kms", "key_id": key_id})
            return bytes(resp["Plaintext"])
        except Exception as exc:
            append_audit(
                "crypto",
                "cmk_unwrap_failure",
                {"backend": "aws_kms", "key_id": key_id, "error": str(exc)},
            )
            raise

    def rotate_kek(self, key_id: str) -> str:
        client = self._client()
        resp = client.enable_key_rotation(KeyId=key_id)
        version = str(resp.get("Version", "rotated"))
        append_audit("crypto", "cmk_rotate", {"backend": "aws_kms", "key_id": key_id, "kek_version": version})
        return version


class AzureKeyVaultBackend:
    def __init__(self, *, vault_url: str) -> None:
        self.vault_url = vault_url.rstrip("/")

    def wrap_data_key(self, key_id: str, plaintext_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        try:
            from azure.identity import DefaultAzureCredential
            from azure.keyvault.keys.crypto import CryptographyClient, KeyWrapAlgorithm
        except ImportError as exc:
            raise ImportError("Azure KV backend requires azure-identity and azure-keyvault-keys") from exc
        credential = DefaultAzureCredential()
        client = CryptographyClient(vault_url=f"{self.vault_url}/keys/{key_id}", credential=credential)
        try:
            result = client.wrap_key(KeyWrapAlgorithm.rsa_oaep_256, plaintext_dek)
            append_audit("crypto", "cmk_wrap_success", {"backend": "azure_kv", "key_id": key_id})
            return bytes(result.encrypted_key)
        except Exception as exc:
            append_audit("crypto", "cmk_wrap_failure", {"backend": "azure_kv", "key_id": key_id, "error": str(exc)})
            raise

    def unwrap_data_key(self, key_id: str, wrapped_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        try:
            from azure.identity import DefaultAzureCredential
            from azure.keyvault.keys.crypto import CryptographyClient, KeyWrapAlgorithm
        except ImportError as exc:
            raise ImportError("Azure KV backend requires azure-identity and azure-keyvault-keys") from exc
        credential = DefaultAzureCredential()
        client = CryptographyClient(vault_url=f"{self.vault_url}/keys/{key_id}", credential=credential)
        try:
            result = client.unwrap_key(KeyWrapAlgorithm.rsa_oaep_256, wrapped_dek)
            append_audit("crypto", "cmk_unwrap_success", {"backend": "azure_kv", "key_id": key_id})
            return bytes(result.key)
        except Exception as exc:
            append_audit("crypto", "cmk_unwrap_failure", {"backend": "azure_kv", "key_id": key_id, "error": str(exc)})
            raise

    def rotate_kek(self, key_id: str) -> str:
        append_audit("crypto", "cmk_rotate", {"backend": "azure_kv", "key_id": key_id, "note": "operator-led"})
        return "rotated"


class VaultTransitBackend:
    def __init__(self, *, address: str, mount: str = "transit", token: Optional[str] = None) -> None:
        self.address = address.rstrip("/")
        self.mount = mount
        self.token = token or os.environ.get("VAULT_TOKEN")

    def _headers(self) -> Dict[str, str]:
        if not self.token:
            raise ValueError("Vault transit requires VAULT_TOKEN")
        return {"X-Vault-Token": self.token}

    def wrap_data_key(self, key_id: str, plaintext_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        try:
            import httpx
        except ImportError as exc:
            raise ImportError("Vault transit backend requires httpx") from exc
        payload = {
            "plaintext": base64.b64encode(plaintext_dek).decode("ascii"),
            "context": base64.b64encode(json.dumps(dict(context), sort_keys=True).encode()).decode("ascii"),
        }
        url = f"{self.address}/v1/{self.mount}/encrypt/{key_id}"
        try:
            resp = httpx.post(url, json=payload, headers=self._headers(), timeout=30.0)
            resp.raise_for_status()
            cipher = resp.json()["data"]["ciphertext"]
            append_audit("crypto", "cmk_wrap_success", {"backend": "vault_transit", "key_id": key_id})
            return cipher.encode("utf-8")
        except Exception as exc:
            append_audit(
                "crypto",
                "cmk_wrap_failure",
                {"backend": "vault_transit", "key_id": key_id, "error": str(exc)},
            )
            raise

    def unwrap_data_key(self, key_id: str, wrapped_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        try:
            import httpx
        except ImportError as exc:
            raise ImportError("Vault transit backend requires httpx") from exc
        payload = {
            "ciphertext": wrapped_dek.decode("utf-8"),
            "context": base64.b64encode(json.dumps(dict(context), sort_keys=True).encode()).decode("ascii"),
        }
        url = f"{self.address}/v1/{self.mount}/decrypt/{key_id}"
        try:
            resp = httpx.post(url, json=payload, headers=self._headers(), timeout=30.0)
            resp.raise_for_status()
            plain_b64 = resp.json()["data"]["plaintext"]
            append_audit("crypto", "cmk_unwrap_success", {"backend": "vault_transit", "key_id": key_id})
            return base64.b64decode(plain_b64)
        except Exception as exc:
            append_audit(
                "crypto",
                "cmk_unwrap_failure",
                {"backend": "vault_transit", "key_id": key_id, "error": str(exc)},
            )
            raise

    def rotate_kek(self, key_id: str) -> str:
        append_audit("crypto", "cmk_rotate", {"backend": "vault_transit", "key_id": key_id})
        return "rotated"


class Pkcs11HsmBackend:
    """PKCS#11 HSM — optional PyKCS11; used for sovereign deployments."""

    def __init__(self, *, library_path: str, slot_id: int = 0) -> None:
        self.library_path = library_path
        self.slot_id = slot_id

    def _session(self):
        try:
            import PyKCS11
        except ImportError as exc:
            raise ImportError("PKCS#11 backend requires optional PyKCS11") from exc
        lib = PyKCS11.PyKCS11Lib()
        lib.load(self.library_path)
        return lib, lib.openSession(self.slot_id)

    def wrap_data_key(self, key_id: str, plaintext_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        raise NotImplementedError(
            f"PKCS#11 wrap for key {key_id!r} must be wired to site HSM objects — use FakeKmsBackend in tests"
        )

    def unwrap_data_key(self, key_id: str, wrapped_dek: bytes, *, context: Mapping[str, str]) -> bytes:
        raise NotImplementedError(f"PKCS#11 unwrap for key {key_id!r} is site-specific")

    def rotate_kek(self, key_id: str) -> str:
        append_audit("crypto", "cmk_rotate", {"backend": "pkcs11", "key_id": key_id})
        return "rotated"


def _context_aad(key_id: str, context: Mapping[str, str]) -> bytes:
    material = json.dumps({"key_id": key_id, **dict(context)}, sort_keys=True).encode("utf-8")
    return _WRAP_INFO + material


_BACKENDS: Dict[str, CustomerManagedKeyBackend] = {}


def get_customer_managed_backend(backend_name: str) -> CustomerManagedKeyBackend:
    if backend_name in _BACKENDS:
        return _BACKENDS[backend_name]
    cfg = get_medx_crypto_config()
    spec = cfg.kms_backends.get(backend_name) or {}
    kind = str(spec.get("kind") or "fake")
    if kind == "fake":
        backend: CustomerManagedKeyBackend = FakeKmsBackend()
    elif kind == "aws":
        backend = AwsKmsBackend(
            region=str(spec.get("region") or "us-east-1"),
            endpoint_url=spec.get("endpoint_url"),
        )
    elif kind == "azure":
        backend = AzureKeyVaultBackend(vault_url=str(spec.get("vault_url") or ""))
    elif kind == "vault_transit":
        backend = VaultTransitBackend(
            address=str(spec.get("address") or "https://127.0.0.1:8200"),
            mount=str(spec.get("mount") or "transit"),
        )
    elif kind == "pkcs11":
        backend = Pkcs11HsmBackend(
            library_path=str(spec.get("library_path") or ""),
            slot_id=int(spec.get("slot_id") or 0),
        )
    else:
        raise ValueError(f"unknown KMS backend kind {kind!r} for {backend_name!r}")
    _BACKENDS[backend_name] = backend
    return backend


def set_customer_managed_backend_for_tests(name: str, backend: CustomerManagedKeyBackend) -> None:
    _BACKENDS[name] = backend


def reset_customer_managed_backend_cache() -> None:
    _BACKENDS.clear()


def backend_for_tenant(tenant_id: str) -> tuple[CustomerManagedKeyBackend, TenantKeyRef]:
    ref = get_medx_crypto_config().tenant_key_mapping.get(tenant_id)
    if ref is None:
        raise KeyError(tenant_id)
    return get_customer_managed_backend(ref.backend), ref
