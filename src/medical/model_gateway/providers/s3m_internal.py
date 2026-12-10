"""
S3M-internal provider — Abraxas vLLM and llm_core CPU engines (domain-isolated from quad-engine).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.medical.admission import evaluate_model_admission
from src.medical.model_gateway.config import engine_transport
from src.medical.model_gateway.llm_core_local import load_llm_core_local_engine
from src.medical.model_gateway.messages import messages_to_prompt_fields
from src.medical.model_gateway.models import GatewayRequest, ProviderKind, TokenUsage
from src.medical.model_gateway.providers.base import ProviderInvokeResult
from src.llm_core.backends.vllm_attestation import AttestationError
from src.llm_core.backends.vllm_backend import VllmBackend, VllmUrlPolicyError, validate_vllm_base_url


@dataclass
class S3MInternalProvider:
    """Routes MEDX clinical inference to sovereign on-prem engines only."""

    provider_id: str
    kind: ProviderKind = ProviderKind.INTERNAL_S3M
    manifest_dir: str = "configs/model_manifests"
    transport_overrides: Optional[Dict[str, Dict[str, Any]]] = None
    _vllm_backends: Dict[str, VllmBackend] = field(default_factory=dict, init=False, repr=False)
    _local_engines: Dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    def health(self) -> bool:
        return True

    def invoke(
        self,
        request: GatewayRequest,
        *,
        model_id: str,
        deadline_ms: int,
    ) -> ProviderInvokeResult:
        del deadline_ms
        admission = evaluate_model_admission(model_id)
        if not admission.inference_allowed:
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error=f"admission_denied:{';'.join(admission.reasons)}",
            )

        transport_cfg = self._resolve_transport(model_id)
        if not transport_cfg:
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error="unknown_engine_transport",
            )

        prompt, system_prompt = messages_to_prompt_fields(tuple(request.messages))
        if not prompt.strip():
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error="empty_prompt",
            )

        transport = str(transport_cfg.get("transport") or "vllm_private").strip().lower()
        if transport == "llm_core_local":
            return self._invoke_llm_core(model_id, prompt, system_prompt, request, transport_cfg)
        return self._invoke_vllm(model_id, prompt, request, transport_cfg)

    def _invoke_vllm(
        self,
        model_id: str,
        prompt: str,
        request: GatewayRequest,
        transport_cfg: Dict[str, Any],
    ) -> ProviderInvokeResult:
        try:
            backend = self._get_vllm_backend(model_id, transport_cfg)
        except VllmUrlPolicyError as exc:
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error=str(exc),
            )

        if not backend._loaded:  # noqa: SLF001
            try:
                backend.load()
            except AttestationError as exc:
                return ProviderInvokeResult(
                    content="",
                    parsed=None,
                    citations=[],
                    usage=TokenUsage(),
                    error=f"attestation_failed:{exc}",
                )
        if not backend._loaded:  # noqa: SLF001
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error="vllm_backend_not_loaded",
            )

        raw = backend.generate(
            prompt,
            max_tokens=request.max_output_tokens,
            temperature=request.temperature,
        )
        if raw.get("error"):
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error=str(raw.get("error")),
            )

        usage = TokenUsage(
            input_tokens=int(raw.get("prompt_tokens") or 0),
            output_tokens=int(raw.get("tokens_generated") or 0),
        )
        return ProviderInvokeResult(
            content=str(raw.get("response") or ""),
            parsed=None,
            citations=list(request.evidence_refs[:1]),
            usage=usage,
            model_revision=str(transport_cfg.get("vllm", {}).get("model_name") or model_id),
            latency_ms=int(raw.get("latency_ms") or 0),
        )

    def _invoke_llm_core(
        self,
        model_id: str,
        prompt: str,
        system_prompt: Optional[str],
        request: GatewayRequest,
        transport_cfg: Dict[str, Any],
    ) -> ProviderInvokeResult:
        del transport_cfg
        engine = self._local_engines.get(model_id)
        if engine is None:
            engine = load_llm_core_local_engine(model_id, manifest_dir=self.manifest_dir)
            self._local_engines[model_id] = engine
        if not engine.backend.loaded:
            engine.load()
        if not engine.backend.loaded:
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error="llm_core_local_not_loaded",
            )
        output = engine.generate(
            prompt,
            max_tokens=request.max_output_tokens,
            temperature=request.temperature,
            top_p=0.9,
            system_prompt=system_prompt,
        )
        if output.error:
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error=str(output.error),
            )
        return ProviderInvokeResult(
            content=str(output.text or ""),
            parsed=None,
            citations=list(request.evidence_refs[:1]),
            usage=TokenUsage(
                input_tokens=int(output.prompt_tokens),
                output_tokens=int(output.tokens_generated),
            ),
            model_revision=engine.runtime_format,
            latency_ms=int(output.latency_ms),
        )

    def _resolve_transport(self, model_id: str) -> Dict[str, Any]:
        if self.transport_overrides and model_id in self.transport_overrides:
            return dict(self.transport_overrides[model_id])
        return engine_transport(model_id)

    def _get_vllm_backend(self, model_id: str, transport_cfg: Dict[str, Any]) -> VllmBackend:
        cached = self._vllm_backends.get(model_id)
        if cached is not None:
            return cached
        vllm_cfg = dict(transport_cfg.get("vllm") or {})
        base_url = str(vllm_cfg.get("base_url") or "")
        internal = vllm_cfg.get("internal_hostnames") or []
        validate_vllm_base_url(base_url, frozenset(str(h) for h in internal))
        backend = VllmBackend(
            model_path=str(vllm_cfg.get("model_name") or model_id),
            config=vllm_cfg,
        )
        self._vllm_backends[model_id] = backend
        return backend