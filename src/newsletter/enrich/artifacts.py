"""Verify discovered artifacts and attach GitHub/Hugging Face metrics."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from newsletter.enrich.github import fetch_repo_stats
from newsletter.enrich.huggingface import fetch_model_stats
from newsletter.enrich.primary_sources import (
    discover_primary_artifacts,
    parse_github_repo,
    parse_hf_model_id,
)


@dataclass
class EnrichedArtifact:
    """Verified primary-source artifact with optional live adoption metrics."""

    kind: str
    url: str
    verified: bool
    github_stars: int | None = None
    hf_downloads: int | None = None
    hf_likes: int | None = None
    license_spdx: str | None = None
    language: str | None = None
    latest_release_tag: str | None = None
    latest_release_at: str | None = None
    stars_delta_24h: int | None = None
    stars_delta_7d: int | None = None


def verify_url(url: str, *, user_agent: str, timeout_seconds: float = 8.0, client: httpx.Client | None = None) -> bool:
    """Return True if URL resolves with HTTP status < 400."""
    owns_client = client is None
    http = client or httpx.Client(
        timeout=timeout_seconds,
        headers={"User-Agent": user_agent},
        follow_redirects=True,
    )
    try:
        resp = http.head(url)
        if resp.status_code == 405:
            resp = http.get(url)
        return resp.status_code < 400
    except Exception:
        return False
    finally:
        if owns_client:
            http.close()


def enrich_article_artifacts(
    article_url: str,
    outbound_links: list[str],
    primary_domains: list[str],
    *,
    user_agent: str,
    github_token: str = "",
    client: httpx.Client | None = None,
) -> list[EnrichedArtifact]:
    """Discover, verify, and measure all primary artifacts for an article."""
    pairs = discover_primary_artifacts(article_url, outbound_links, primary_domains)
    results: list[EnrichedArtifact] = []

    for kind, url in pairs:
        stars: int | None = None
        downloads: int | None = None
        likes: int | None = None
        license_spdx: str | None = None
        language: str | None = None
        latest_release_tag: str | None = None
        latest_release_at: str | None = None
        verified = False

        if kind == "repo":
            parsed = parse_github_repo(url)
            if parsed:
                stats = fetch_repo_stats(
                    parsed[0], parsed[1], user_agent=user_agent, token=github_token, client=client
                )
                if stats:
                    verified = True
                    stars = stats["stars"]
                    license_spdx = stats.get("license") or None
                    language = stats.get("language") or None
                    latest_release_tag = stats.get("latest_release_tag") or None
                    latest_release_at = stats.get("latest_release_at") or None
        elif kind == "model":
            model_id = parse_hf_model_id(url)
            if model_id:
                stats = fetch_model_stats(model_id, user_agent=user_agent, client=client)
                if stats:
                    verified = True
                    downloads = stats["downloads"]
                    likes = stats["likes"]
        else:
            verified = verify_url(url, user_agent=user_agent, client=client)

        results.append(
            EnrichedArtifact(
                kind=kind,
                url=url,
                verified=verified,
                github_stars=stars,
                hf_downloads=downloads,
                hf_likes=likes,
                license_spdx=license_spdx,
                language=language,
                latest_release_tag=latest_release_tag,
                latest_release_at=latest_release_at,
            )
        )
    return results
