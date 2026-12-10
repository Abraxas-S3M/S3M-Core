"""Map chat-style gateway messages to backend prompt fields."""

from __future__ import annotations

from typing import List, Optional, Tuple

from src.medical.model_gateway.models import GatewayMessage


def messages_to_prompt_fields(
    messages: tuple[GatewayMessage, ...],
) -> Tuple[str, Optional[str]]:
    system_parts: List[str] = []
    dialogue_parts: List[str] = []
    for msg in messages:
        role = str(msg.role or "user").strip().lower()
        content = str(msg.content or "").strip()
        if not content:
            continue
        if role == "system":
            system_parts.append(content)
        else:
            dialogue_parts.append(f"{role}: {content}")
    prompt = "\n".join(dialogue_parts).strip()
    system_prompt = "\n\n".join(system_parts).strip() if system_parts else None
    if not prompt and system_prompt:
        prompt = system_prompt
        system_prompt = None
    return prompt, system_prompt