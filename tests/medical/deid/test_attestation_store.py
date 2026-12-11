"""Hash-chained de-identification attestation store."""

from __future__ import annotations

from src.medical.deid.attestation import DeidAttestationStore
from src.medical.deid.models import DeidAttestation, DeidMethod, ResidualRiskCheck


def test_attestation_round_trip_and_chain(tmp_path) -> None:
    store = DeidAttestationStore(str(tmp_path / "deid.db"))
    att = DeidAttestation(
        attestation_id="deid-test-001",
        method=DeidMethod.SAFE_HARBOR,
        tool_versions={"presidio": "test"},
        config_sha256="a" * 64,
        input_sha256="b" * 64,
        output_sha256="c" * 64,
        residual_risk_checks=ResidualRiskCheck(passed=True),
        created_at="2026-01-01T00:00:00Z",
    )
    store.append(att)
    loaded = store.get("deid-test-001")
    assert loaded is not None
    assert loaded.output_sha256 == "c" * 64
    assert store.verify_chain()["valid"]
