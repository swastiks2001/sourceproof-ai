"""arXiv API ingestion adapter (Atom XML)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import feedparser
import httpx

from newsletter.ingest.normalize import RawArticle

ARXIV_API_URL = "https://export.arxiv.org/api/query"


def parse_arxiv_xml(
    xml_text: str,
    category: str,
    *,
    lookback_hours: int = 36,
    now: datetime | None = None,
) -> list[RawArticle]:
    """Parse arXiv Atom XML into normalized RawArticle items."""
    parsed = feedparser.parse(xml_text)
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=lookback_hours)
    articles: list[RawArticle] = []

    for entry in parsed.entries:
        link = entry.get("id") or entry.get("link")
        title = entry.get("title")
        if not link or not title:
            continue
        published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        published_at = (
            datetime(*published_parsed[:6], tzinfo=UTC) if published_parsed else None
        )
        if published_at and published_at < cutoff:
            continue
        authors = [a.get("name", "") for a in entry.get("authors", []) if a.get("name")]
        author_str = ", ".join(authors[:3]) if authors else None
        summary = " ".join(str(entry.get("summary", "")).split())
        articles.append(
            RawArticle(
                url=str(link),
                title=str(title),
                source=f"arXiv {category}",
                author=author_str,
                published_at=published_at,
                summary_raw=summary[:2000],
            )
        )
    return articles


def fetch_arxiv_categories(
    categories: list[str],
    *,
    max_results_per_category: int = 15,
    lookback_hours: int = 36,
    user_agent: str,
    timeout_seconds: float = 20.0,
    client: httpx.Client | None = None,
) -> list[RawArticle]:
    """Fetch recent papers from arXiv across configured categories."""
    seen: dict[str, RawArticle] = {}
    owns_client = client is None
    http = client or httpx.Client(
        timeout=timeout_seconds,
        headers={"User-Agent": user_agent},
        follow_redirects=True,
    )
    try:
        for cat in categories:
            params: dict[str, Any] = {
                "search_query": f"cat:{cat}",
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": max_results_per_category,
            }
            resp = http.get(ARXIV_API_URL, params=params)
            resp.raise_for_status()
            for item in parse_arxiv_xml(resp.text, cat, lookback_hours=lookback_hours):
                seen.setdefault(item.url_hash, item)
    finally:
        if owns_client:
            http.close()
    return list(seen.values())
