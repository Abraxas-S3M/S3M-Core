"""
MEDX-local llm_core path — CPU GGUF/ONNX/OpenVINO without military EngineID coupling.

Tactical context: clinical models stay in configs/medical; quad-engine enums are not extended.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from src.edge_runtime.model_manifest import ModelManifest
from src.llm_core.backends.backend_factory import BackendFactory as RuntimeBackendFactory
from src.llm_core.backends.base import BackendOutput


@dataclass
class ManifestLocalEngine:
    """Thin runner over manifest-selected backends when model_id is not in EngineID."""

    model_id: str
    backend: Any
    runtime_format: str

    def load(self) -> bool:
        return bool(self.backend.load())

    def health_check(self) -> Dict[str, Any]:
        return dict(self.backend.health_check())

    def generate(
        self,
        prompt: str,
        *,
        max_tokens: int,
        temperature: float,
        top_p: float,
        system_prompt: Optional[str] = None,
    ) -> BackendOutput:
        if hasattr(self.backend, "generate") and _accepts_system_prompt(self.backend):
            raw = self.backend.generate(
                prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=top_p,
                system_prompt=system_prompt,
            )
            if isinstance(raw, BackendOutput):
                return raw
            if isinstance(raw, dict):
                return _dict_to_backend_output(raw, self.model_id)
        result = self.backend.generate(
            prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=top_p,
        )
        if isinstance(result, BackendOutput):
            return result
        if isinstance(result, dict):
            return _dict_to_backend_output(result, self.model_id)
        raise TypeError(f"Unexpected backend generate result: {type(result)}")


def _accepts_system_prompt(backend: Any) -> bool:
    import inspect

    try:
        sig = inspect.signature(backend.generate)
    except (TypeError, ValueError):
        return False
    return "system_prompt" in sig.parameters


def _dict_to_backend_output(raw: Dict[str, Any], model_id: str) -> BackendOutput:
    return BackendOutput(
        text=str(raw.get("response") or raw.get("text") or ""),
        tokens_generated=int(raw.get("tokens_generated") or raw.get("completion_tokens") or 0),
        prompt_tokens=int(raw.get("prompt_tokens") or 0),
        latency_ms=float(raw.get("latency_ms") or 0.0),
        model_name=str(raw.get("model_name") or model_id),
        error=raw.get("error"),
    )


def load_llm_core_local_engine(
    model_id: str,
    *,
    manifest_dir: str = "configs/model_manifests",
    variant_tag: Optional[str] = None,
) -> ManifestLocalEngine:
    """
    Prefer InferenceEngine.from_manifest when military registry recognizes the model;
    otherwise bind MEDX manifests directly to llm_core backends (domain isolation).
    """
    from src.llm_core.inference_engine import InferenceEngine

    try:
        engine = InferenceEngine.from_manifest(model_id, variant_tag=variant_tag, manifest_dir=manifest_dir)
        if engine.backend is not None:
            return ManifestLocalEngine(
                model_id=model_id,
                backend=engine.backend,
                runtime_format=str(getattr(engine.backend, "runtime_format", "gguf")),
            )
    except ValueError:
        pass

    manifest = ModelManifest.load(model_id=model_id, manifest_dir=manifest_dir)
    variant = manifest.get_best_cpu_variant(variant_tag=variant_tag)
    runtime = str(variant.runtime_format).strip().lower()

    if runtime in {"gguf", "llama.cpp", "llama_cpp"}:
        from src.llm_core.backends.factory import BackendFactory

        backend = BackendFactory.create(model_id=manifest.model_id, variant=variant)
    else:
        model_path = str(variant.file_path or model_id)
        config = {"task_type": "medx_clinical", "lab_mode": True}
        backend = RuntimeBackendFactory.create(runtime, model_path, config)

    return ManifestLocalEngine(model_id=model_id, backend=backend, runtime_format=runtime)