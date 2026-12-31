"""LLM-based claim and evidence extraction (arithmetic happens in score.py)."""

from __future__ import annotations

import json
from typing import Any

from newsletter.llm.client import LLMClient
from newsletter.llm.prompts import get_active_prompt
from newsletter.llm.schemas import ExtractedClaimsBatchOutput, ExtractedClaimsOutput


def extract_signal_evidence_batch(
    items: list[dict[str, Any]],
    *,
    client: LLMClient,
    prompt_overrides: dict[str, str] | None = None,
) -> ExtractedClaimsBatchOutput:
    """Extract claims and evidence flags for ALL top stories in ONE batched call."""
    prompt = get_active_prompt("extract_claims", overrides=prompt_overrides)
    payload = [
        {
            "article_id": str(it.get("article_id", it.get("id", ""))),
            "title": str(it.get("title", "")),
            "source": str(it.get("source", "")),
            "artifacts": [
                {"kind": a.get("kind"), "url": a.get("url"), "verified": bool(a.get("verified"))}
                for a in it.get("artifacts", [])
            ],
            "text": str(it.get("content") or it.get("summary_raw") or "")[:1800],
        }
        for it in items
    ]
    system = (
        prompt.system
        + "\nReturn one entry in `items` for every input story, matching its `article_id`."
    )
    user_msg = (
        "Extract factual claims and evidence flags for ALL stories inside <source>...</source>:\n"
        f"<source>\n{json.dumps(payload, indent=2)}\n</source>"
    )
    return client.invoke_structured(
        role="extractor",
        system=system,
        user=user_msg,
        schema=ExtractedClaimsBatchOutput,
    )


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
