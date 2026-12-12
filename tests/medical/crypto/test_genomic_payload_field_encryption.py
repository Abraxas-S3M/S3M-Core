"""Genomic evidence store field-encryption pilot (MX-18 + MX-40)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from src.medical.crypto.field_encryption import is_encrypted_field_value
from src.medical.crypto.kms_backends import FakeKmsBackend, reset_customer_managed_backend_cache, set_customer_managed_backend_for_tests
from src.medical.genomic.intake import load_fixture_file, parse_fixture_document
from src.medical.genomic.payload_encryption import migrate_genomic_payload_fields
from src.medical.genomic.store import GenomicEvidenceStore, migrate_genomic_schema
from src.medical.genomic.crypto_keys import reset_genomic_field_key_ring_cache


@pytest.fixture()
def genomic_encrypted_stack(tmp_path):
    fake = FakeKmsBackend()
    set_customer_managed_backend_for_tests("fake_kms", fake)
    reset_genomic_field_key_ring_cache()
    db_path = tmp_path / "genomic-enc.sqlite3"
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    migrate_genomic_schema(conn)
    store = GenomicEvidenceStore(conn=conn)
    yield store, conn
    conn.close()
    reset_customer_managed_backend_cache()
    reset_genomic_field_key_ring_cache()


def test_genomic_intake_stores_encrypted_payload(genomic_encrypted_stack) -> None:
    store, conn = genomic_encrypted_stack
    fixture = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "genomic" / "01_initial_report_v1.json"
    payload = parse_fixture_document(json.loads(fixture.read_text(encoding="utf-8")))
    result = store.intake_report(payload)
    assert result["outcome"] == "accepted"
    row = store.get_revision(result["revision_id"])
    assert is_encrypted_field_value(str(row["payload_json"]))
    from src.medical.genomic.payload_encryption import maybe_decrypt_payload

    decrypted = json.loads(maybe_decrypt_payload(str(row["payload_json"])))
    assert decrypted["report_id"] == payload.report_id
    assert store.match_key_for_revision(result["revision_id"]) is not None


def test_genomic_payload_migration_from_plaintext(genomic_encrypted_stack) -> None:
    store, conn = genomic_encrypted_stack
    fixture = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "genomic" / "01_initial_report_v1.json"
    payload = parse_fixture_document(json.loads(fixture.read_text(encoding="utf-8")))
    storage = payload.to_storage_dict()
    conn.execute(
        """
        INSERT INTO genomic_lab_report_revision
        (revision_id, patient_id, source_id, source_namespace, report_id, upstream_version,
         predecessor_revision_id, learned_at, medx_recorded_at, payload_json, match_key_digest,
         intake_outcome, semantic_digest, amended, superseded_by_revision_id)
        VALUES ('plain-rev', ?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL, 'accepted', 'digest', 0, NULL);
        """,
        (
            payload.patient_id,
            payload.source_id,
            payload.source_namespace,
            payload.report_id,
            payload.upstream_version,
            payload.learned_at,
            payload.learned_at,
            json.dumps(storage, ensure_ascii=True),
        ),
    )
    conn.commit()
    updated = migrate_genomic_payload_fields(conn, tenant_id="synthetic-tenant-a")
    assert updated == 1
    row = conn.execute(
        "SELECT payload_json FROM genomic_lab_report_revision WHERE revision_id='plain-rev';"
    ).fetchone()
    assert is_encrypted_field_value(str(row["payload_json"]))
