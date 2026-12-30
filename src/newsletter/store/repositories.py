"""Relational repository helpers for articles, artifacts, and source health."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from newsletter.ingest.normalize import RawArticle
from newsletter.store.db import get_connection


def upsert_articles(articles: list[RawArticle], database_url: str | None = None) -> int:
    """Upsert normalized articles by `url_hash`, returning count processed."""
    if not articles:
        return 0

    sql = """
        INSERT INTO articles (url, url_hash, title, source, author, published_at, summary_raw, content)
        VALUES (%(url)s, %(url_hash)s, %(title)s, %(source)s, %(author)s, %(published_at)s, %(summary_raw)s, %(content)s)
        ON CONFLICT (url_hash) DO UPDATE SET
            title = EXCLUDED.title,
            summary_raw = CASE WHEN LENGTH(EXCLUDED.summary_raw) > LENGTH(articles.summary_raw)
                               THEN EXCLUDED.summary_raw ELSE articles.summary_raw END,
            content = CASE WHEN LENGTH(EXCLUDED.content) > LENGTH(articles.content)
                           THEN EXCLUDED.content ELSE articles.content END
    """
    with get_connection(database_url) as conn:
        with conn.cursor() as cur:
            for item in articles:
                cur.execute(
                    sql,
                    {
                        "url": item.url,
                        "url_hash": item.url_hash,
                        "title": item.title,
                        "source": item.source,
                        "author": item.author,
                        "published_at": item.published_at,
                        "summary_raw": item.summary_raw,
                        "content": item.content,
                    },
                )
        conn.commit()
    return len(articles)


def fetch_recent_articles(
    limit: int = 100, database_url: str | None = None
) -> list[dict[str, Any]]:
    """Fetch most recent articles from the database."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT id, url, url_hash, title, source, author, published_at,
                       summary_raw, content, category, relevance_score, thread_id
                FROM articles
                ORDER BY COALESCE(published_at, created_at) DESC
                LIMIT %s
                """,
            (limit,),
        )
        return list(cur.fetchall())


def upsert_source_health(
    source_name: str,
    url: str,
    succeeded: bool,
    error: str | None = None,
    degraded_after: int = 3,
    disabled_after: int = 7,
    database_url: str | None = None,
) -> str:
    """Update health status for a single feed source and return the new status."""
    now = datetime.now(UTC)
    with get_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT consecutive_failures FROM source_health WHERE source_name = %s",
                (source_name,),
            )
            row = cur.fetchone()
            prev_failures = int(row["consecutive_failures"]) if row else 0

            if succeeded:
                failures = 0
                status = "healthy"
                last_ok = now
            else:
                failures = prev_failures + 1
                if failures >= disabled_after:
                    status = "disabled"
                elif failures >= degraded_after:
                    status = "degraded"
                else:
                    status = "healthy"
                last_ok = None

            cur.execute(
                """
                INSERT INTO source_health (source_name, url, status, consecutive_failures, last_error, last_ok_at, last_run_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (source_name) DO UPDATE SET
                    url = EXCLUDED.url,
                    status = EXCLUDED.status,
                    consecutive_failures = EXCLUDED.consecutive_failures,
                    last_error = EXCLUDED.last_error,
                    last_ok_at = COALESCE(EXCLUDED.last_ok_at, source_health.last_ok_at),
                    last_run_at = EXCLUDED.last_run_at
                """,
                (source_name, url, status, failures, error, last_ok, now),
            )
        conn.commit()
    return status


def upsert_artifact(
    *,
    article_id: str,
    thread_id: str | None,
    kind: str,
    url: str,
    verified: bool,
    github_stars: int | None = None,
    hf_downloads: int | None = None,
    hf_likes: int | None = None,
    database_url: str | None = None,
) -> None:
    """Insert or update a discovered primary-source artifact."""
    with get_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO artifacts (thread_id, article_id, kind, url, verified, github_stars, hf_downloads, hf_likes, measured_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (article_id, url) DO UPDATE SET
                    verified = EXCLUDED.verified,
                    github_stars = COALESCE(EXCLUDED.github_stars, artifacts.github_stars),
                    hf_downloads = COALESCE(EXCLUDED.hf_downloads, artifacts.hf_downloads),
                    hf_likes = COALESCE(EXCLUDED.hf_likes, artifacts.hf_likes),
                    measured_at = NOW()
                """,
                (thread_id, article_id, kind, url, verified, github_stars, hf_downloads, hf_likes),
            )
        conn.commit()
