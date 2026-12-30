"""Novelty check (RAG 2): compare updated threads against prior `thread_events`."""

from __future__ import annotations

from typing import Any

from newsletter.llm.client import LLMClient
from newsletter.llm.prompts import get_active_prompt
from newsletter.llm.schemas import NoveltyOutput


def check_article_novelty(
    *,
    thread_title: str,
    prior_events: list[dict[str, Any]],
    article_title: str,
    article_source: str,
    article_date: str,
    article_text: str,
    client: LLMClient,
) -> NoveltyOutput:
    """Ask the novelty prompt whether an updated thread article adds genuinely new facts."""
    if not prior_events:
        return NoveltyOutput(
            is_novel=True,
            what_changed="First report in this story thread.",
            reasoning="No prior thread events exist.",
        )

    events_text = "\n".join(
        f"- [{ev.get('event_date', 'unknown')}] {ev.get('what_changed', '')}"
        for ev in prior_events
    )
    prompt = get_active_prompt("novelty")
    user_msg = prompt.user.format(
        thread_title=thread_title,
        prior_events=events_text,
        article_title=article_title,
        article_source=article_source,
        article_date=article_date,
        article_text=article_text[:3000],
    )
    return client.invoke_structured(
        role="extractor",
        system=prompt.system,
        user=user_msg,
        schema=NoveltyOutput,
    )
