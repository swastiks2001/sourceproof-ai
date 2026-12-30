"""GitHub REST API enrichment for repository metrics and trending AI repos."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from newsletter.ingest.normalize import RawArticle

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"


def _headers(user_agent: str, token: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": user_agent,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_repo_stats(
    owner: str,
    repo: str,
    *,
    user_agent: str,
    token: str = "",
    timeout_seconds: float = 10.0,
    client: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """Fetch stargazers count and metadata for a GitHub repository."""
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, headers=_headers(user_agent, token))
    try:
        resp = http.get(f"{GITHUB_API}/repos/{owner}/{repo}")
        if resp.status_code != 200:
            return None
        data = resp.json()
        return {
            "stars": int(data.get("stargazers_count", 0)),
            "forks": int(data.get("forks_count", 0)),
            "description": str(data.get("description") or ""),
            "url": str(data.get("html_url") or f"https://github.com/{owner}/{repo}"),
        }
    except Exception as exc:
        logger.debug("GitHub stats failed for %s/%s: %s", owner, repo, exc)
        return None
    finally:
        if owns_client:
            http.close()


def fetch_trending_ai_repos(
    topics: list[str],
    *,
    min_stars: int = 100,
    limit: int = 15,
    user_agent: str,
    token: str = "",
    timeout_seconds: float = 12.0,
    client: httpx.Client | None = None,
) -> list[RawArticle]:
    """Fetch recently updated high-star AI repos from GitHub search API."""
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, headers=_headers(user_agent, token))
    seen: dict[str, RawArticle] = {}
    try:
        for topic in topics:
            resp = http.get(
                f"{GITHUB_API}/search/repositories",
                params={
                    "q": f"topic:{topic} stars:>={min_stars}",
                    "sort": "updated",
                    "order": "desc",
                    "per_page": min(limit, 15),
                },
            )
            resp.raise_for_status()
            for item in resp.json().get("items", []):
                html_url = item.get("html_url")
                full_name = item.get("full_name")
                if not html_url or not full_name:
                    continue
                stars = item.get("stargazers_count", 0)
                desc = item.get("description") or ""
                article = RawArticle(
                    url=str(html_url),
                    title=f"GitHub: {full_name}",
                    source="GitHub Trending AI",
                    summary_raw=f"{desc} ({stars} stars)".strip(),
                )
                seen.setdefault(article.url_hash, article)
    finally:
        if owns_client:
            http.close()
    return list(seen.values())[:limit]
