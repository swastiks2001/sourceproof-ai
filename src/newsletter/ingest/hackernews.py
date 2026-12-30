"""Hacker News Algolia API ingestion adapter."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from newsletter.ingest.normalize import RawArticle


def parse_hn_hits(payload: dict[str, Any], min_points: int = 100) -> list[RawArticle]:
    """Convert HN Algolia JSON response into normalized RawArticle entries."""
    articles: list[RawArticle] = []
    for hit in payload.get("hits", []):
        points = int(hit.get("points") or 0)
        if points < min_points:
            continue
        url = hit.get("url")
        title = hit.get("title")
        if not url or not title:
            continue
        created_at = hit.get("created_at_i")
        published_at = (
            datetime.fromtimestamp(int(created_at), tz=UTC) if created_at else None
        )
        object_id = hit.get("objectID", "")
        summary = f"Hacker News discussion ({points} points, {hit.get('num_comments', 0)} comments). https://news.ycombinator.com/item?id={object_id}"
        articles.append(
            RawArticle(
                url=str(url),
                title=str(title),
                source="Hacker News",
                author=str(hit["author"]) if hit.get("author") else None,
                published_at=published_at,
                summary_raw=summary,
            )
        )
    return articles


def fetch_hackernews(
    *,
    api_url: str,
    queries: list[str],
    min_points: int = 100,
    lookback_hours: int = 36,
    max_results: int = 30,
    user_agent: str,
    timeout_seconds: float = 15.0,
    client: httpx.Client | None = None,
) -> list[RawArticle]:
    """Query HN Algolia API across AI keywords and deduplicate by URL hash."""
    since_ts = int((datetime.now(UTC) - timedelta(hours=lookback_hours)).timestamp())
    seen: dict[str, RawArticle] = {}
    owns_client = client is None
    http = client or httpx.Client(
        timeout=timeout_seconds,
        headers={"User-Agent": user_agent},
        follow_redirects=True,
    )
    try:
        for query in queries:
            resp = http.get(
                api_url,
                params={
                    "query": query,
                    "tags": "story",
                    "numericFilters": f"created_at_i>{since_ts},points>={min_points}",
                    "hitsPerPage": max_results,
                },
            )
            resp.raise_for_status()
            for item in parse_hn_hits(resp.json(), min_points=min_points):
                seen.setdefault(item.url_hash, item)
    finally:
        if owns_client:
            http.close()
    return list(seen.values())
