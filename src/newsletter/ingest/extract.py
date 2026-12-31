"""Article body and outbound link extraction with timeouts."""

from __future__ import annotations

import logging
from urllib.parse import urljoin

import httpx
import trafilatura
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


def extract_outbound_links(html: str, base_url: str, limit: int = 40) -> list[str]:
    """Extract unique HTTP(S) outbound links from raw HTML."""
    soup = BeautifulSoup(html, "html.parser")
    seen: set[str] = set()
    links: list[str] = []
    for tag in soup.find_all("a", href=True):
        href = str(tag["href"]).strip()
        if not href or href.startswith(("#", "mailto:", "javascript:")):
            continue
        full = urljoin(base_url, href)
        if not full.startswith(("http://", "https://")):
            continue
        if full not in seen:
            seen.add(full)
            links.append(full)
        if len(links) >= limit:
            break
    return links


def fetch_and_extract(
    url: str,
    *,
    user_agent: str,
    timeout_seconds: float = 12.0,
    max_chars: int = 8000,
    client: httpx.Client | None = None,
    robots: object | None = None,
) -> tuple[str, list[str]]:
    """Fetch a webpage (respecting robots.txt) and return `(clean_text, outbound_links)`."""
    if robots is not None and hasattr(robots, "is_allowed") and not robots.is_allowed(url, client=client):
        logger.info("Skipping %s (disallowed by robots.txt)", url)
        return "", []
    owns_client = client is None
    http = client or httpx.Client(
        timeout=timeout_seconds,
        headers={"User-Agent": user_agent},
        follow_redirects=True,
    )
    try:
        resp = http.get(url)
        resp.raise_for_status()
        html = resp.text
        text = trafilatura.extract(html, include_comments=False, include_tables=False) or ""
        links = extract_outbound_links(html, url)
        return text[:max_chars], links
    except Exception as exc:
        logger.debug("Extraction failed for %s: %s", url, exc)
        return "", []
    finally:
        if owns_client:
            http.close()
