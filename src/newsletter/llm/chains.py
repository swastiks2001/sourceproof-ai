"""Typed LangChain/LLM workflow chains for ranking, writing, lenses, and editing."""

from __future__ import annotations

import json
from typing import Any

from newsletter.config import load_personas_config
from newsletter.llm.client import LLMClient
from newsletter.llm.prompts import get_active_prompt
from newsletter.llm.schemas import (
    EditorOutput,
    LensBatchOutput,
    RankBatchOutput,
    WrittenBatchOutput,
    WrittenItem,
)


def rank_articles_batch(
    articles: list[dict[str, Any]],
    *,
    client: LLMClient,
    prompt_overrides: dict[str, str] | None = None,
) -> RankBatchOutput:
    """Rank a batch of candidate articles via `ranker` using compact 250-char snippets."""
    prompt = get_active_prompt("rank", overrides=prompt_overrides)
    compact = [
        {
            "article_id": str(a.get("id", a.get("article_id", ""))),
            "title": str(a.get("title", "")),
            "source": str(a.get("source", "")),
            "summary": str(a.get("summary_raw", ""))[:250],
        }
        for a in articles
    ]
    user_msg = prompt.user.format(articles_json=json.dumps(compact, indent=2))
    return client.invoke_structured(
        role="ranker",
        system=prompt.system,
        user=user_msg,
        schema=RankBatchOutput,
    )


def write_items_batch(
    items: list[dict[str, Any]],
    *,
    client: LLMClient,
    prompt_overrides: dict[str, str] | None = None,
) -> WrittenBatchOutput:
    """Draft blurbs for multiple stories in ONE batched LLM call (saves ~85% of writer RPD)."""
    prompt = get_active_prompt("write", overrides=prompt_overrides)
    payload = [
        {
            "article_id": str(it.get("article_id", it.get("id", ""))),
            "title": str(it.get("title", "")),
            "source": str(it.get("source", "")),
            "category": str(it.get("category", "Models & Tools")),
            "signal_score": int(it.get("signal_score", 0)),
            "signal_label": str(it.get("signal_label", "Single-source / rumor")),
            "verified_artifacts": [
                {"kind": a.get("kind"), "url": a.get("url")}
                for a in it.get("artifacts", [])
                if a.get("verified")
            ],
            "source_text": str(it.get("content") or it.get("summary_raw") or "")[:1800],
        }
        for it in items
    ]
    system = (
        prompt.system
        + "\nReturn one entry in `items` for every input story, matching its `article_id`."
    )
    user_msg = (
        "Draft calm, source-grounded blurbs for ALL stories inside <source>...</source>:\n"
        f"<source>\n{json.dumps(payload, indent=2)}\n</source>"
    )
    return client.invoke_structured(
        role="writer",
        system=system,
        user=user_msg,
        schema=WrittenBatchOutput,
    )


def write_newsletter_item(
    item: dict[str, Any],
    *,
    client: LLMClient,
    prompt_overrides: dict[str, str] | None = None,
) -> WrittenItem:
    """Draft a single source-grounded blurb with verified receipts and optional Try-it line."""
    prompt = get_active_prompt("write", overrides=prompt_overrides)
    artifacts = item.get("artifacts", [])
    verified = [a for a in artifacts if a.get("verified")]
    artifacts_text = (
        "\n".join(f"- [{a.get('kind')}] {a.get('url')}" for a in verified)
        if verified
        else "None verified."
    )
    user_msg = prompt.user.format(
        title=item.get("title", ""),
        source=item.get("source", ""),
        category=item.get("category", "Models & Tools"),
        signal_score=item.get("signal_score", 0),
        signal_label=item.get("signal_label", "Single-source / rumor"),
        thread_context=item.get("thread_context") or "New story thread.",
        artifacts_text=artifacts_text,
        source_text=(item.get("content") or item.get("summary_raw") or "")[:3500],
    )
    return client.invoke_structured(
        role="writer",
        system=prompt.system,
        user=user_msg,
        schema=WrittenItem,
    )


def generate_role_lenses(
    items: list[dict[str, Any]],
    *,
    client: LLMClient,
    prompt_overrides: dict[str, str] | None = None,
) -> LensBatchOutput:
    """Generate role-specific lines for all personas in a single batched LLM call."""
    prompt = get_active_prompt("lens", overrides=prompt_overrides)
    personas_cfg = load_personas_config().get("personas", {})
    roles_text = "\n".join(
        f"- {role_key} ({meta.get('label', role_key)}): {meta.get('focus', '')}"
        for role_key, meta in personas_cfg.items()
    )
    stories = [
        {
            "article_id": str(it.get("article_id", it.get("id", ""))),
            "title": str(it.get("title", "")),
            "blurb": str(it.get("blurb", "")),
        }
        for it in items
    ]
    user_msg = prompt.user.format(
        roles_text=roles_text,
        stories_json=json.dumps(stories, indent=2),
    )
    return client.invoke_structured(
        role="ranker",
        system=prompt.system,
        user=user_msg,
        schema=LensBatchOutput,
    )


def edit_newsletter_issue(
    issue_date: str,
    items: list[dict[str, Any]],
    *,
    client: LLMClient,
    prompt_overrides: dict[str, str] | None = None,
) -> EditorOutput:
    """Generate subject, intro, 3-bullet TL;DR, and the single must-read pick."""
    prompt = get_active_prompt("editor", overrides=prompt_overrides)
    compact = [
        {
            "article_id": str(it.get("article_id", it.get("id", ""))),
            "title": str(it.get("title", "")),
            "category": str(it.get("category", "")),
            "signal_score": it.get("signal_score", 0),
            "signal_label": str(it.get("signal_label", "")),
            "blurb": str(it.get("blurb", "")),
        }
        for it in items
    ]
    user_msg = prompt.user.format(
        issue_date=issue_date,
        stories_json=json.dumps(compact, indent=2),
    )
    return client.invoke_structured(
        role="writer",
        system=prompt.system,
        user=user_msg,
        schema=EditorOutput,
    )
