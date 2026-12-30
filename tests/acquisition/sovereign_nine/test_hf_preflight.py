"""HF preflight with stub client (no network)."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence

from src.acquisition.sovereign_nine.catalog import load_catalog
from src.acquisition.sovereign_nine.hf_preflight import preflight_catalog_upstream
from src.acquisition.sovereign_nine.preflight import run_sovereign_nine_preflight

CATALOG = "configs/sovereign_nine/acquisition_catalog.yaml"


def _load_mistral_small_stub() -> Any:
    from tests.acquisition.sovereign_nine.test_mistral_small_4_preflight import MistralSmall4StubHf

    return MistralSmall4StubHf()


def _load_mistral_large_3_stub() -> Any:
    from tests.acquisition.sovereign_nine.test_mistral_large_3_preflight import MistralLarge3StubHf

    return MistralLarge3StubHf()


def _load_snowflake_stub() -> Any:
    from tests.acquisition.sovereign_nine.test_snowflake_arctic_preflight import SnowflakeArcticStubHf

    return SnowflakeArcticStubHf()


def _load_grok_stub() -> Any:
    from tests.acquisition.sovereign_nine.test_grok_1_preflight import Grok1StubHf

    return Grok1StubHf()


def _load_gpt_oss_stub() -> Any:
    from tests.acquisition.sovereign_nine.test_hf_preflight_layouts import GptOssStubHf

    return GptOssStubHf()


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
    path: str = ""
    lfs: Any = None


class _StubHf:
    def __init__(self) -> None:
        self._mistral_small = _load_mistral_small_stub()
        self._mistral_large_3 = _load_mistral_large_3_stub()
        self._snowflake = _load_snowflake_stub()
        self._grok = _load_grok_stub()
        self._gpt_oss = _load_gpt_oss_stub()

    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        if "gpt-oss-120b" in repo_id:
            return self._gpt_oss.repo_info(repo_id, repo_type=repo_type, revision=revision)
        if "Mistral-Small-4-119B" in repo_id:
            return self._mistral_small.repo_info(repo_id, repo_type=repo_type, revision=revision)
        if "mistral-large-3" in repo_id:
            return self._mistral_large_3.repo_info(repo_id, repo_type=repo_type, revision=revision)
        if "snowflake-arctic" in repo_id:
            return self._snowflake.repo_info(repo_id, repo_type=repo_type, revision=revision)
        if "grok-1" in repo_id:
            return self._grok.repo_info(repo_id, repo_type=repo_type, revision=revision)
        gated = "meta-llama" in repo_id or "meta-models" in repo_id
        license_id = "other" if "nvidia/" in repo_id or "Mistral-Large-4" in repo_id or gated else "apache-2.0"
        siblings = [
            _Sibling("config.json"),
            _Sibling("tokenizer.json"),
            _Sibling("LICENSE"),
            _Sibling("model.safetensors.index.json"),
            _Sibling("model-00001-of-00002.safetensors"),
            _Sibling("model-00002-of-00002.safetensors"),
            _Sibling("model-fp8-00001-of-00002.safetensors"),
        ]
        return _RepoInfo(
            sha="abc123def456",  # pragma: allowlist secret
            siblings=siblings,
            card_data=_Card(license=license_id),
            gated=gated,
        )

    def get_paths_info(
        self,
        repo_id: str,
        paths: Sequence[str],
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> Sequence[Any]:
        if "gpt-oss-120b" in repo_id:
            return self._gpt_oss.get_paths_info(repo_id, paths, repo_type=repo_type, revision=revision)
        if "Mistral-Small-4-119B" in repo_id:
            return self._mistral_small.get_paths_info(
                repo_id, paths, repo_type=repo_type, revision=revision
            )
        return [_PathInfo(size=2048, path=p) for p in paths]

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> str:
        if "gpt-oss-120b" in repo_id:
            return self._gpt_oss.hf_hub_download(
                repo_id, filename, repo_type=repo_type, revision=revision
            )
        if "Mistral-Small-4-119B" in repo_id:
            return self._mistral_small.hf_hub_download(
                repo_id, filename, repo_type=repo_type, revision=revision
            )
        if "mistral-large-3" in repo_id:
            return self._mistral_large_3.hf_hub_download(
                repo_id, filename, repo_type=repo_type, revision=revision
            )
        if "snowflake-arctic" in repo_id:
            return self._snowflake.hf_hub_download(repo_id, filename, repo_type=repo_type, revision=revision)
        if "grok-1" in repo_id:
            return self._grok.hf_hub_download(repo_id, filename, repo_type=repo_type, revision=revision)
        payload = {
            "metadata": {"format": "bf16"},
            "weight_map": {
                "layer.0": "model-00001-of-00002.safetensors",
                "layer.1": "model-00002-of-00002.safetensors",
            },
        }
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(payload, fh)
        fh.close()
        return fh.name


def test_preflight_passes_with_stub_hf() -> None:
    report = run_sovereign_nine_preflight(catalog_path=CATALOG, skip_r2=True, hf_client=_StubHf())
    assert report.status == "PASS"
    assert len(report.upstream_models) == 9
    le_chonk = next(m for m in report.upstream_models if m["model_id"] == "mistral_large_4_le_chonk")
    assert le_chonk["skip_upstream_weight_enumeration"] is True
    grok = next(m for m in report.upstream_models if m["model_id"] == "grok_1")
    assert grok["skip_upstream_weight_enumeration"] is True


def test_upstream_selects_index_layout_not_all_weights() -> None:
    catalog = load_catalog(CATALOG)
    rows = preflight_catalog_upstream(catalog, _StubHf())
    gpt = next(r for r in rows if r.model_id == "gpt_oss_120b")
    assert gpt.layout is not None
    assert gpt.weight_shard_count == 15
    assert gpt.weight_bytes > 0
    assert "original/model" not in "".join(gpt.layout.weight_paths)