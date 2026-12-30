"""LLM-based claim and evidence extraction (arithmetic happens in score.py)."""

from __future__ import annotations

from typing import Any

from newsletter.llm.client import LLMClient
from newsletter.llm.prompts import get_active_prompt
from newsletter.llm.schemas import ExtractedClaimsOutput


def extract_signal_evidence(
    *,
    title: str,
    source: str,
    text: str,
    artifacts: list[dict[str, Any]],
    client: LLMClient,
    prompt_overrides: dict[str, str] | None = None,
) -> ExtractedClaimsOutput:
    """Use the `extractor` role to extract claims and evidence flags for one story."""
    prompt = get_active_prompt("extract_claims", overrides=prompt_overrides)
    artifacts_str = (
        "\n".join(f"- [{a.get('kind')}] {a.get('url')} (verified={a.get('verified')})" for a in artifacts)
        if artifacts
        else "None"
    )
    user_msg = prompt.user.format(
        title=title,
        source=source,
        artifacts=artifacts_str,
        text=text[:3500],
    )
    return client.invoke_structured(
        role="extractor",
        system=prompt.system,
        user=user_msg,
        schema=ExtractedClaimsOutput,
    )
