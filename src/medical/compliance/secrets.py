"""Credential-shaped patterns for evidence-pack refusal (mirrors model_gateway.repo_secrets)."""

from __future__ import annotations

import re
from typing import Pattern, Sequence, Tuple

# Mission: block accidental inclusion of vendor keys in auditor zip bundles.
CREDENTIAL_PATTERNS: Sequence[Tuple[str, Pattern[str]]] = (
    ("xai_api_key", re.compile(r"\bxai-[A-Za-z0-9]{24,}\b")),
    ("openai_style_sk", re.compile(r"\bsk-(?:live|test|proj)-[A-Za-z0-9]{10,}\b")),
    ("openai_style_sk_long", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{34,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9-]{20,}\b")),
)
