"""HF preflight with stub client (no network)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Sequence

from src.acquisition.sovereign_nine.catalog import load_catalog
from src.acquisition.sovereign_nine.hf_preflight import preflight_catalog_upstream
from src.acquisition.sovereign_nine.preflight import run_sovereign_nine_preflight

CATALOG = "configs/sovereign_nine/acquisition_catalog.yaml"


@dataclass
class _Sibling:
    rfilename: str


@dataclass
class _Card:
    license: str


@dataclass
class _RepoInfo:
    sha: str
    siblings: List[_Sibling]
    card_data: _Card
    gated: bool = False


@dataclass
class _PathInfo:
    size: int


class _StubHf:
    def repo_info(self, repo_id: str, *, repo_type: str = "model") -> Any:
        if repo_id.startswith("microsoft/Phi"):
            license_id = "mit"
        elif "Mistral-Large" in repo_id or "Devstral-2" in repo_id:
            license_id = "other"
        else:
            license_id = "apache-2.0"
        return _RepoInfo(
            sha="abc123",
            siblings=[_Sibling("model-00001-of-00002.safetensors"), _Sibling("config.json")],
            card_data=_Card(license=license_id),
        )

    def get_paths_info(self, repo_id: str, paths: Sequence[str], *, repo_type: str = "model") -> Sequence[Any]:
        return [_PathInfo(size=1024) for _ in paths]


def test_preflight_passes_with_stub_hf() -> None:
    report = run_sovereign_nine_preflight(catalog_path=CATALOG, skip_r2=True, hf_client=_StubHf())
    assert report.status == "PASS"
    assert report.ready_for_full_transfer is False
    assert len(report.upstream_models) == 9


def test_upstream_counts_weight_shards() -> None:
    catalog = load_catalog(CATALOG)
    rows = preflight_catalog_upstream(catalog, _StubHf())
    assert rows[0].weight_shard_count == 1
    assert rows[0].weight_bytes == 1024