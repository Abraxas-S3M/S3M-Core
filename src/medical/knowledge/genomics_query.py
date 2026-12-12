"""Genomics knowledge query parsing — assembly build must be explicit before variant lookup."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


class GenomeBuildMismatchError(ValueError):
    """Raised when query build disagrees with the connector or caller context."""


@dataclass(frozen=True)
class BuildScopedQuery:
    genome_build: str
    body: str


def _normalize_build(raw: str) -> str:
    value = raw.strip()
    if not value:
        raise ValueError("genome_build is required")
    upper = value.upper().replace("HG", "G")
    if upper in ("GRCH37", "B37", "HG19"):
        return "GRCh37"
    if upper in ("GRCH38", "B38", "HG38"):
        return "GRCh38"
    raise ValueError(f"unsupported genome_build: {raw!r}")


def parse_build_scoped_query(
    query: str,
    *,
    required_build: Optional[str] = None,
    allow_implicit_build: bool = False,
    default_build: str = "GRCh38",
) -> BuildScopedQuery:
    """
    Parse ``build:GRCh38|…`` or ``GRCh38|…`` scoped queries.

    Variant-level lookups must include a build unless ``allow_implicit_build`` (tests only).
    """
    raw = (query or "").strip()
    if not raw:
        raise ValueError("query is required")

    build: Optional[str] = None
    body = raw

    if raw.lower().startswith("build:"):
        _prefix, rest = raw.split(":", 1)
        build_part, _, tail = rest.partition("|")
        build = _normalize_build(build_part)
        body = tail.strip() if tail else rest.strip()
    elif "|" in raw and raw.split("|", 1)[0].upper().startswith("GRCH"):
        build_part, body = raw.split("|", 1)
        build = _normalize_build(build_part)
        body = body.strip()

    if build is None:
        if allow_implicit_build:
            build = _normalize_build(default_build)
        else:
            raise ValueError(
                "variant knowledge queries must state genome build as build:GRCh38|<query> or GRCh38|<query>"
            )

    if required_build is not None:
        expected = _normalize_build(required_build)
        if build != expected:
            raise GenomeBuildMismatchError(
                f"genome build mismatch: query requires {expected} but scoped query used {build}"
            )

    return BuildScopedQuery(genome_build=build, body=body)


def assert_build_matches(scoped: BuildScopedQuery, connector_default_build: str) -> None:
    expected = _normalize_build(connector_default_build)
    if scoped.genome_build != expected:
        raise GenomeBuildMismatchError(
            f"connector expects {expected}; query scoped to {scoped.genome_build}"
        )
