"""RSS/Atom feed ingestion with timeouts and safe per-feed failure isolation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser
import httpx

from newsletter.ingest.normalize import RawArticle

logger = logging.getLogger(__name__)


def _parse_entry_date(entry: dict[str, Any]) -> datetime | None:
    """Extract a timezone-aware datetime from a feedparser entry."""
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=UTC)
            except (TypeError, ValueError):
                continue
    for key in ("published", "updated"):
        raw = entry.get(key)
        if raw:
            try:
                dt = parsedate_to_datetime(str(raw))
                return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
            except (TypeError, ValueError):
                continue
    return None


def parse_feed_xml(
    xml_text: str,
    source_name: str,
    *,
    lookback_hours: int = 36,
    now: datetime | None = None,
) -> list[RawArticle]:
    """Parse RSS/Atom XML text into normalized RawArticle objects."""
    parsed = feedparser.parse(xml_text)
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=lookback_hours)
    articles: list[RawArticle] = []

    for entry in parsed.entries:
        link = entry.get("link")
        title = entry.get("title")
        if not link or not title:
            continue
        published_at = _parse_entry_date(entry)
        if published_at and published_at < cutoff:
            continue
        summary = entry.get("summary") or entry.get("description") or ""
        author = entry.get("author")
        articles.append(
            RawArticle(
                url=str(link),
                title=str(title),
                source=source_name,
                author=str(author) if author else None,
                published_at=published_at,
                summary_raw=str(summary)[:2000],
            )
        )
    return articles


def fetch_rss_feed(
    name: str,
    url: str,
    *,
    user_agent: str,
    lookback_hours: int = 36,
    timeout_seconds: float = 15.0,
    client: httpx.Client | None = None,
) -> list[RawArticle]:
    """Fetch and parse a single RSS/Atom feed with timeout."""
    owns_client = client is None
    http = client or httpx.Client(
        timeout=timeout_seconds,
        headers={"User-Agent": user_agent},
        follow_redirects=True,
    )
    try:
        response = http.get(url)
        response.raise_for_status()
        return parse_feed_xml(response.text, name, lookback_hours=lookback_hours)
    finally:
        if owns_client:
            http.close()
