# MEDX cryptography posture (MX-28, MX-40)

Synthetic MEDX stores health and genomic artifacts. This document describes algorithm
choices, FIPS enforcement, customer-managed keys, and what is **not** validated in this
repository.

## Volume encryption (required)

Application-level envelopes and field encryption **do not replace disk encryption**.
Every deployment profile (MX-42) must enable full-volume or database storage encryption
using a **FIPS 140-3 validated cryptographic module** on the host or managed service.

## Crypto suites

| Suite ID | KEM / key agreement | AEAD | Signature | Notes |
|----------|---------------------|------|-----------|-------|
| `medx-classical-v1` | X25519 | AES-256-GCM | Ed25519 | Legacy/dev default |
| `medx-classical-fips-v1` | ECDH P-384 | AES-256-GCM | ECDSA P-384 | FIPS classical floor |
| `medx-hybrid-pq-v1` | X25519 + ML-KEM-768 (liboqs) | AES-256-GCM | Ed25519 | PQ augment; classical floor via SHA-384 HKDF |
| `medx-hybrid-pq-fips-v1` | ECDH P-384 + ML-KEM-768 | AES-256-GCM | ECDSA P-384 | FIPS classical floor + PQ |

Configuration: `configs/medical/medx_crypto.yaml` (`fips_required`). When `true`,
legacy X25519/Ed25519-only suites are refused and startup self-test fails closed if the
OpenSSL FIPS provider is not active.

**liboqs / ML-KEM is not a FIPS-validated module.** Hybrid suites always derive AEAD keys
from an approved classical secret combined with the PQ output; security never depends on
liboqs alone when FIPS is required.

## Key hierarchy (text diagram)

```
Tenant CMK (AWS KMS / Azure KV / Vault transit / PKCS#11 HSM)
    └── wraps DEK / field data keys (never stored plaintext outside HSM/KMS)
MEDX envelope recipient KEM keypair (per site or per domain)
    └── encapsulates per-envelope DEK (HKDF-SHA256 or HKDF-SHA384)
Signing keypair
    └── authenticates envelope AAD + ciphertext
```

Tenant → CMK mapping lives in `configs/medical/medx_crypto.yaml`. Key use, rotation, and
failures append to the hash-chained audit log via `append_audit("crypto", ...)`.

## Field-level encryption

`encrypt_field` / `decrypt_field` bind AEAD to `store|column|row_id` and tenant. Pilot:
`genomic_lab_report_revision.payload_json` for tenants listed under
`field_encryption.genomic_lab_report_revision.enabled_for_tenants`.

## Rotation procedure

1. **KEK rotation (customer-managed):** Operator rotates CMK in the cloud HSM/KMS console.
2. **DEK re-wrap:** Run `rewrap_wrapped_data_key` / `rewrap_genomic_field_deks` so stored
   `wrapped_dek_b64` blobs are re-wrapped without decrypting clinical payloads at rest.
3. **Suite migration:** Use `migrate_envelope` to re-seal content under a stronger
   `MedxCryptoSuite` when policy minimum increases.

## What is validated vs not

| Component | FIPS-validated in this repo? |
|-----------|------------------------------|
| OpenSSL FIPS provider (host) | Operator responsibility when `fips_required` |
| `cryptography` / AES-GCM / ECDH P-384 / ECDSA P-384 | Uses host OpenSSL module |
| liboqs ML-KEM-768 | **No** — augment only |
| `FakeKmsBackend` / dev keystores | **No** — synthetic tests only |
| Application Python code | Not a cryptographic module |

## References

- Intended use: `docs/medical/intended_use/crypto.yaml`
- Policy gate: `src/medical/crypto/policy.py`, `src/medical/crypto/fips.py`
- Customer-managed adapters: `src/medical/crypto/kms_backends.py`