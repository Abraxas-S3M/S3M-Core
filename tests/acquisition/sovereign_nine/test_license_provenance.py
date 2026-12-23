"""License provenance when publishers omit standalone LICENSE files."""

from __future__ import annotations

from dataclasses import dataclass

from src.acquisition.sovereign_nine.license_provenance import resolve_license_provenance


@dataclass
class _Card:
    license: str


@dataclass
class _RepoInfo:
    card_data: _Card
    tags: list[str]


def test_blocks_when_metadata_and_file_absent() -> None:
    info = _RepoInfo(card_data=_Card(license=""), tags=[])
    _, blockers = resolve_license_provenance(
        repo_info=info,
        sibling_names=["config.json"],
        expected_license="apache-2.0",
        publisher="Example Publisher",
        repository="org/model",
        source_revision="deadbeef",
    )
    assert "missing_license_provenance" in blockers