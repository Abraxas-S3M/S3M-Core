"""MX-49 licence clearance gates for knowledge source fragments."""

from __future__ import annotations

from src.medical.knowledge.config import _source_config_from_raw, load_knowledge_config


def test_gnomad_disabled_without_licence_clearance() -> None:
    raw = {
        "display_name": "gnomAD",
        "commercial_use": "requires_licence",
        "licence_cleared": False,
        "allowed_hosts": ["gnomad.broadinstitute.org"],
        "base_url": "https://gnomad.broadinstitute.org/api/",
        "licence": "test",
        "cache_ttl_seconds": 1,
        "rate_limit_per_second": 1,
        "record_id_kind": "id",
    }
    scfg = _source_config_from_raw("gnomad_test", raw, default_ttl=60)
    assert scfg.enabled is False


def test_engineering_fragments_include_clinvar_and_cpic() -> None:
    cfg = load_knowledge_config()
    assert "clinvar" in cfg.sources
    assert "cpic" in cfg.sources
    assert cfg.sources["open_targets"].licence
