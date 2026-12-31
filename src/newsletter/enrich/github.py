"""GitHub REST API enrichment for repository metrics, releases, and momentum-based AI repos."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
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


def _parse_iso_dt(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def fetch_repo_stats(
    owner: str,
    repo: str,
    *,
    user_agent: str,
    token: str = "",
    timeout_seconds: float = 10.0,
    include_latest_release: bool = True,
    client: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """Fetch stars, license, language, description, and optional latest release metadata."""
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, headers=_headers(user_agent, token))
    try:
        resp = http.get(f"{GITHUB_API}/repos/{owner}/{repo}")
        if resp.status_code != 200:
            return None
        data = resp.json()
        license_info = data.get("license") or {}
        spdx = str(license_info.get("spdx_id") or "")
        if spdx == "NOASSERTION":
            spdx = ""
        stats: dict[str, Any] = {
            "full_name": str(data.get("full_name") or f"{owner}/{repo}"),
            "stars": int(data.get("stargazers_count", 0)),
            "forks": int(data.get("forks_count", 0)),
            "description": str(data.get("description") or ""),
            "language": str(data.get("language") or ""),
            "license": spdx,
            "created_at": data.get("created_at"),
            "url": str(data.get("html_url") or f"https://github.com/{owner}/{repo}"),
            "latest_release_tag": "",
            "latest_release_at": None,
            "latest_release_url": "",
        }
        if include_latest_release:
            try:
                rel = http.get(f"{GITHUB_API}/repos/{owner}/{repo}/releases/latest")
                if rel.status_code == 200:
                    rdata = rel.json()
                    stats["latest_release_tag"] = str(rdata.get("tag_name") or "")
                    stats["latest_release_at"] = rdata.get("published_at") or rdata.get("created_at")
                    stats["latest_release_url"] = str(rdata.get("html_url") or "")
            except Exception as exc:
                logger.debug("GitHub latest release lookup failed for %s/%s: %s", owner, repo, exc)
        return stats
    except Exception as exc:
        logger.debug("GitHub stats failed for %s/%s: %s", owner, repo, exc)
        return None
    finally:
        if owns_client:
            http.close()


def fetch_recent_repo_releases(
    notable_repos: list[str],
    *,
    lookback_hours: int = 72,
    limit: int = 10,
    user_agent: str,
    token: str = "",
    timeout_seconds: float = 12.0,
    now: datetime | None = None,
    client: httpx.Client | None = None,
) -> list[RawArticle]:
    """Fetch recent GitHub releases for notable AI repositories."""
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, headers=_headers(user_agent, token))
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=lookback_hours)
    articles: list[RawArticle] = []
    try:
        for full_name in notable_repos:
            if "/" not in full_name:
                continue
            owner, repo = full_name.split("/", 1)
            try:
                resp = http.get(f"{GITHUB_API}/repos/{owner}/{repo}/releases/latest")
                if resp.status_code != 200:
                    continue
                data = resp.json()
                published_at = _parse_iso_dt(data.get("published_at") or data.get("created_at"))
                if published_at is None or published_at < cutoff:
                    continue
                tag = str(data.get("tag_name") or "").strip()
                rel_name = str(data.get("name") or tag).strip()
                body = " ".join(str(data.get("body") or "").split())[:900]
                html_url = str(data.get("html_url") or f"https://github.com/{full_name}/releases")
                title = f"{repo} releases {rel_name}" if rel_name and tag not in rel_name else f"{repo} {tag} released"
                articles.append(
                    RawArticle(
                        url=html_url,
                        title=title.strip(),
                        source="GitHub Releases",
                        published_at=published_at,
                        summary_raw=f"Release {tag} of {full_name}. {body}".strip(),
                    )
                )
                if len(articles) >= limit:
                    break
            except Exception as exc:
                logger.debug("GitHub release check failed for %s: %s", full_name, exc)
    finally:
        if owns_client:
            http.close()
    return articles


def fetch_trending_ai_repos(
    topics: list[str],
    *,
    min_stars: int = 100,
    min_star_delta: int = 5,
    limit: int = 15,
    lookback_days: int = 7,
    user_agent: str,
    token: str = "",
    timeout_seconds: float = 12.0,
    now: datetime | None = None,
    snapshot_delta_fn: Callable[[str, int], tuple[int | None, int | None]] | None = None,
    require_delta: bool = False,
    client: httpx.Client | None = None,
) -> list[RawArticle]:
    """Fetch AI repos with real momentum (created recently sorted by stars + star-snapshot deltas)."""
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, headers=_headers(user_agent, token))
    seen: dict[str, RawArticle] = {}
    since_date = ((now or datetime.now(UTC)) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    try:
        for topic in topics:
            resp = http.get(
                f"{GITHUB_API}/search/repositories",
                params={
                    "q": f"topic:{topic} stars:>={min_stars} created:>={since_date}",
                    "sort": "stars",
                    "order": "desc",
                    "per_page": min(limit, 15),
                },
            )
            resp.raise_for_status()
            for item in resp.json().get("items", []):
                html_url = item.get("html_url")
                full_name = str(item.get("full_name") or "")
                if not html_url or not full_name:
                    continue
                stars = int(item.get("stargazers_count") or 0)
                forks = int(item.get("forks_count") or 0)
                desc = str(item.get("description") or "").strip()
                created_at = _parse_iso_dt(item.get("created_at")) or datetime.now(UTC)

                delta_24h: int | None = None
                delta_7d: int | None = None
                if snapshot_delta_fn is not None:
                    delta_24h, delta_7d = snapshot_delta_fn(full_name, stars)
                    best_delta = delta_24h if delta_24h is not None else delta_7d
                    if best_delta is not None and best_delta < min_star_delta:
                        continue
                    if require_delta and best_delta is None:
                        continue

                repo_short = full_name.split("/", 1)[-1]
                title = f"{repo_short}: {desc[:64]}" if desc else f"{full_name} gains traction on GitHub"
                delta_note = ""
                if delta_7d is not None and delta_7d > 0:
                    delta_note = f" (+{delta_7d} stars/7d)"
                elif delta_24h is not None and delta_24h > 0:
                    delta_note = f" (+{delta_24h} stars/24h)"
                summary = f"{desc} ({stars} stars{delta_note}, {forks} forks, repo: {full_name})".strip()
                article = RawArticle(
                    url=str(html_url),
                    title=title,
                    source="GitHub Trending AI",
                    published_at=created_at,
                    summary_raw=summary,
                )
                seen.setdefault(article.url_hash, article)
    finally:
        if owns_client:
            http.close()
    return list(seen.values())[:limit]
