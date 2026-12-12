"""Fake KMS adapter wrap/unwrap/rotate — no network."""

from __future__ import annotations

import base64
import json

import pytest

from src.medical.crypto.kms_backends import (
    AwsKmsBackend,
    AzureKeyVaultBackend,
    FakeKmsBackend,
    Pkcs11HsmBackend,
    VaultTransitBackend,
    reset_customer_managed_backend_cache,
    set_customer_managed_backend_for_tests,
)
from src.medical.crypto.migration import rewrap_wrapped_data_key


def test_fake_kms_wrap_unwrap_round_trip() -> None:
    backend = FakeKmsBackend()
    dek = b"\x01" * 32
    wrapped = backend.wrap_data_key("alias/test", dek, context={"tenant_id": "t1"})
    opened = backend.unwrap_data_key("alias/test", wrapped, context={"tenant_id": "t1"})
    assert opened == dek


def test_rewrap_data_key_after_kek_rotation(monkeypatch) -> None:
    fake = FakeKmsBackend()
    set_customer_managed_backend_for_tests("fake_kms", fake)
    monkeypatch.setattr(
        "src.medical.crypto.kms_backends.backend_for_tenant",
        lambda tenant: (fake, type("R", (), {"key_id": "alias/test", "kek_version": "1", "backend": "fake_kms"})()),
    )
    dek = b"\xab" * 32
    ctx = {
        "tenant_id": "synthetic-tenant-a",
        "store": "genomic_lab_report_revision",
        "column": "payload_json",
        "row_id": "rev-1",
    }
    wrapped_v1 = fake.wrap_data_key("alias/test", dek, context={**ctx, "kek_version": "1"})
    fake.rotate_kek("alias/test")
    new_wrapped, version = rewrap_wrapped_data_key(
        tenant_id="synthetic-tenant-a",
        wrapped_dek=wrapped_v1,
        prior_kek_version="1",
        context={**ctx, "target_kek_version": fake._version},
    )
    assert version == "2"
    opened = fake.unwrap_data_key(
        "alias/test",
        new_wrapped,
        context={**ctx, "kek_version": "2"},
    )
    assert opened == dek
    reset_customer_managed_backend_cache()


def test_aws_backend_lazy_import_blocked(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "boto3":
            raise ImportError("boto3 blocked for test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    backend = AwsKmsBackend(region="us-east-1")
    with pytest.raises(ImportError):
        backend.wrap_data_key("alias/x", b"\x00" * 32, context={})


def test_pkcs11_stub_not_implemented() -> None:
    backend = Pkcs11HsmBackend(library_path="/nonexistent/lib.so")
    with pytest.raises(NotImplementedError):
        backend.wrap_data_key("slot-key", b"\x00" * 32, context={})
