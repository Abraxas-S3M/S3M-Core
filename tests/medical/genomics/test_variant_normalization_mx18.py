"""MX-18 — HGVS normalization and stable VRS identities (recorded fixtures)."""

from __future__ import annotations

import pytest

from src.medical.genomics.normalize import GenomeBuild, HgvsVrsVariantNormalizer, LiftoverProvenance, normalize_variant


def test_equivalent_hgvs_strings_share_vrs_id() -> None:
    a = normalize_variant("NM_000277.2:c.1319G>A")
    b = normalize_variant("NM_000277.2:c.1319g>a")
    c = normalize_variant("NM_000277.2 : c.1319G > A")
    assert a.vrs_id == b.vrs_id == c.vrs_id
    assert a.canonical_hgvs == b.canonical_hgvs


def test_transcript_and_genome_build_preserved() -> None:
    lift = LiftoverProvenance(
        source_build=GenomeBuild.GRCH37,
        target_build=GenomeBuild.GRCH38,
        method="synthetic_liftover_fixture",
        chain_file="SYNTHETIC-hg19ToHg38.over.chain.gz",
    )
    ident = normalize_variant(
        "NM_000277.2:c.1319G>A",
        genome_build=GenomeBuild.GRCH38,
        liftover=lift,
    )
    assert ident.transcript_id == "NM_000277.2"
    assert ident.genome_build == GenomeBuild.GRCH38
    assert ident.liftover is not None
    assert ident.liftover.chain_file.startswith("SYNTHETIC")


def test_invalid_hgvs_rejected() -> None:
    with pytest.raises(ValueError):
        normalize_variant("not-valid-hgvs")


def test_deterministic_vrs_for_unlisted_fixture() -> None:
    norm = HgvsVrsVariantNormalizer()
    first = norm.normalize("NM_012345.1:c.1A>G")
    second = norm.normalize("NM_012345.1:c.1a>g")
    assert first.vrs_id == second.vrs_id
