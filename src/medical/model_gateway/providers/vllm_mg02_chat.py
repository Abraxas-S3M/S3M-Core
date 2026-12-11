"""MG-02: sovereign open-weight models on private vLLM (OpenAI-compatible surface)."""

from __future__ import annotations

from src.medical.model_gateway.providers.openai_compatible_chat import OpenAICompatibleChatProvider
from src.medical.model_gateway.providers.url_policy import MedxVllmUrlPolicyError, validate_vllm_base_url


class Mg02VllmChatProvider(OpenAICompatibleChatProvider):
    """
    Medical inference path to internal vLLM endpoints.

    Tactical context: weights stay on sovereign racks; this adapter reuses the OpenAI-compatible
    wire format but enforces the same private-network URL policy as core-tier MG-02 gateways.
    """

    def complete(self, request):  # type: ignore[no-untyped-def]
        conn = self.entry.connection
        base = str(conn.get("base_url") or "").rstrip("/")
        internal = frozenset(str(h) for h in (conn.get("internal_hostnames") or []) if str(h).strip())
        lab_mode = bool(conn.get("lab_mode", False))
        try:
            validate_vllm_base_url(base, internal)
        except MedxVllmUrlPolicyError as exc:
            if not lab_mode:
                raise RuntimeError(f"mg02_url_policy_denied: {exc}") from exc
        return super().complete(request)
