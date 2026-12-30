"""Hugging Face Hub API enrichment for model metrics and trending models."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from newsletter.ingest.normalize import RawArticle

logger = logging.getLogger(__name__)

HF_API = "https://huggingface.co/api"


def fetch_model_stats(
    model_id: str,
    *,
    user_agent: str,
    timeout_seconds: float = 10.0,
    client: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """Fetch downloads and likes for a Hugging Face model."""
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, headers={"User-Agent": user_agent})
    try:
        resp = http.get(f"{HF_API}/models/{model_id}")
        if resp.status_code != 200:
            return None
        data = resp.json()
        return {
            "downloads": int(data.get("downloads") or 0),
            "likes": int(data.get("likes") or 0),
            "pipeline_tag": str(data.get("pipeline_tag") or ""),
            "url": f"https://huggingface.co/{model_id}",
        }
    except Exception as exc:
        logger.debug("HF stats failed for %s: %s", model_id, exc)
        return None
    finally:
        if owns_client:
            http.close()


def fetch_trending_models(
    *,
    limit: int = 15,
    user_agent: str,
    timeout_seconds: float = 12.0,
    client: httpx.Client | None = None,
) -> list[RawArticle]:
    """Fetch trending models from the Hugging Face Hub API."""
    owns_client = client is None
    http = client or httpx.Client(timeout=timeout_seconds, headers={"User-Agent": user_agent})
    articles: list[RawArticle] = []
    try:
        resp = http.get(
            f"{HF_API}/models",
            params={"sort": "likes7d", "direction": -1, "limit": limit},
        )
        resp.raise_for_status()
        for item in resp.json():
            model_id = item.get("id") or item.get("modelId")
            if not model_id:
                continue
            downloads = item.get("downloads", 0)
            likes = item.get("likes", 0)
            tag = item.get("pipeline_tag") or "model"
            articles.append(
                RawArticle(
                    url=f"https://huggingface.co/{model_id}",
                    title=f"HF Model: {model_id}",
                    source="Hugging Face Trending",
                    summary_raw=f"Task: {tag}. Downloads: {downloads}, Likes: {likes}.",
                )
            )
    finally:
        if owns_client:
            http.close()
    return articles
