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
    limit: int = 100,
    database_url: str | None = None,
    *,
    lookback_hours: int | None = None,
    per_source_limit: int | None = None,
    exclude_used: bool = False,
) -> list[dict[str, Any]]:
    """Fetch recent articles within `lookback_hours`, capped per source and excluding already-used items."""
    conditions: list[str] = []
    params: list[Any] = []
    if lookback_hours is not None:
        conditions.append("COALESCE(a.published_at, a.created_at) >= NOW() - make_interval(hours => %s)")
        params.append(lookback_hours)
    if exclude_used:
        conditions.append("a.thread_id IS NULL")
        conditions.append(
            """NOT EXISTS (
                SELECT 1
                FROM newsletter_items ni
                JOIN newsletters n ON n.id = ni.newsletter_id
                WHERE ni.article_id = a.id AND n.status = 'sent'
            )"""
        )

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        if per_source_limit is not None and per_source_limit > 0:
            sql = f"""
                WITH ranked AS (
                    SELECT a.id, a.url, a.url_hash, a.title, a.source, a.author, a.published_at,
                           a.summary_raw, a.content, a.category, a.relevance_score, a.impact_score, a.thread_id,
                           ROW_NUMBER() OVER (
                               PARTITION BY a.source
                               ORDER BY COALESCE(a.published_at, a.created_at) DESC
                           ) AS rn
                    FROM articles a
                    {where_clause}
                )
                SELECT id, url, url_hash, title, source, author, published_at,
                       summary_raw, content, category, relevance_score, impact_score, thread_id
                FROM ranked
                WHERE rn <= %s
                ORDER BY COALESCE(published_at, NOW()) DESC
                LIMIT %s
            """
            cur.execute(sql, (*params, per_source_limit, limit))
        else:
            sql = f"""
                SELECT a.id, a.url, a.url_hash, a.title, a.source, a.author, a.published_at,
                       a.summary_raw, a.content, a.category, a.relevance_score, a.impact_score, a.thread_id
                FROM articles a
                {where_clause}
                ORDER BY COALESCE(a.published_at, a.created_at) DESC
                LIMIT %s
            """
            cur.execute(sql, (*params, limit))
        return list(cur.fetchall())


def count_articles_in_window(
    lookback_hours: int = 36,
    database_url: str | None = None,
) -> tuple[int, dict[str, int]]:
    """Return `(total_ingested, per_source_counts)` inside `lookback_hours`."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT source, COUNT(*)::int AS cnt
            FROM articles
            WHERE COALESCE(published_at, created_at) >= NOW() - make_interval(hours => %s)
            GROUP BY source
            ORDER BY cnt DESC, source ASC
            """,
            (lookback_hours,),
        )
        rows = list(cur.fetchall())
    per_source = {str(r["source"]): int(r["cnt"]) for r in rows}
    return sum(per_source.values()), per_source


def record_github_star_snapshot(
    repo_full_name: str,
    stars: int,
    forks: int = 0,
    database_url: str | None = None,
) -> tuple[int | None, int | None]:
    """Store a GitHub star snapshot and return `(delta_24h, delta_7d)` vs prior snapshots."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT stars FROM github_star_snapshots
            WHERE repo_full_name = %s AND measured_at <= NOW() - INTERVAL '20 hours'
            ORDER BY measured_at DESC LIMIT 1
            """,
            (repo_full_name,),
        )
        row_24h = cur.fetchone()
        cur.execute(
            """
            SELECT stars FROM github_star_snapshots
            WHERE repo_full_name = %s AND measured_at <= NOW() - INTERVAL '6 days'
            ORDER BY measured_at DESC LIMIT 1
            """,
            (repo_full_name,),
        )
        row_7d = cur.fetchone()
        cur.execute(
            "INSERT INTO github_star_snapshots (repo_full_name, stars, forks) VALUES (%s, %s, %s)",
            (repo_full_name, stars, forks),
        )
        conn.commit()
    d24 = (stars - int(row_24h["stars"])) if row_24h else None
    d7 = (stars - int(row_7d["stars"])) if row_7d else None
    return d24, d7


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
    license_spdx: str | None = None,
    language: str | None = None,
    latest_release_tag: str | None = None,
    latest_release_at: str | None = None,
    stars_delta_24h: int | None = None,
    stars_delta_7d: int | None = None,
    database_url: str | None = None,
) -> None:
    """Insert or update a discovered primary-source artifact."""
    with get_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO artifacts (
                    thread_id, article_id, kind, url, verified, github_stars, hf_downloads, hf_likes,
                    license, language, latest_release_tag, latest_release_at, stars_delta_24h, stars_delta_7d, measured_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                ON CONFLICT (article_id, url) DO UPDATE SET
                    verified = EXCLUDED.verified,
                    github_stars = COALESCE(EXCLUDED.github_stars, artifacts.github_stars),
                    hf_downloads = COALESCE(EXCLUDED.hf_downloads, artifacts.hf_downloads),
                    hf_likes = COALESCE(EXCLUDED.hf_likes, artifacts.hf_likes),
                    license = COALESCE(EXCLUDED.license, artifacts.license),
                    language = COALESCE(EXCLUDED.language, artifacts.language),
                    latest_release_tag = COALESCE(EXCLUDED.latest_release_tag, artifacts.latest_release_tag),
                    latest_release_at = COALESCE(EXCLUDED.latest_release_at, artifacts.latest_release_at),
                    stars_delta_24h = COALESCE(EXCLUDED.stars_delta_24h, artifacts.stars_delta_24h),
                    stars_delta_7d = COALESCE(EXCLUDED.stars_delta_7d, artifacts.stars_delta_7d),
                    measured_at = NOW()
                """,
                (
                    thread_id,
                    article_id,
                    kind,
                    url,
                    verified,
                    github_stars,
                    hf_downloads,
                    hf_likes,
                    license_spdx,
                    language,
                    latest_release_tag,
                    latest_release_at,
                    stars_delta_24h,
                    stars_delta_7d,
                ),
            )
        conn.commit()


def _vec_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


def find_nearest_thread(
    embedding: list[float],
    *,
    window_days: int = 30,
    database_url: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    """Query `threads.centroid` using the pgvector HNSW cosine index within `window_days`."""
    lit = _vec_literal(embedding)
    sql = """
        SELECT id, title, source_count, member_count, centroid::text AS centroid_text,
               1 - (centroid <=> %s::vector) AS similarity
        FROM threads
        WHERE centroid IS NOT NULL
          AND last_update_at >= NOW() - make_interval(days => %s)
        ORDER BY centroid <=> %s::vector
        LIMIT 1
    """
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(sql, (lit, window_days, lit))
            row = cur.fetchone()
            return dict(row) if row else None
    with get_connection(database_url) as c, c.cursor() as cur:
        cur.execute(sql, (lit, window_days, lit))
        row = cur.fetchone()
        return dict(row) if row else None


def parse_vec_literal(text: str | None) -> list[float]:
    if not text:
        return []
    stripped = text.strip().strip("[]")
    if not stripped:
        return []
    return [float(x) for x in stripped.split(",")]


def create_thread_with_article(
    *,
    article_id: str,
    title: str,
    embedding: list[float],
    source: str,
    database_url: str | None = None,
    conn: Any | None = None,
) -> str:
    """Create a new thread row, register distinct outlet in `thread_sources`, and link the article."""
    lit = _vec_literal(embedding)

    def _run(c: Any) -> str:
        with c.cursor() as cur:
            cur.execute(
                """
                INSERT INTO threads (title, centroid, source_count, member_count, last_update_at)
                VALUES (%s, %s::vector, 1, 1, NOW())
                RETURNING id
                """,
                (title, lit),
            )
            thread_id = str(cur.fetchone()["id"])
            cur.execute("UPDATE articles SET thread_id = %s WHERE id = %s", (thread_id, article_id))
            cur.execute(
                """
                INSERT INTO thread_sources (thread_id, source_name)
                VALUES (%s, %s)
                ON CONFLICT (thread_id, source_name) DO NOTHING
                """,
                (thread_id, source),
            )
            cur.execute(
                """
                INSERT INTO thread_events (thread_id, article_id, what_changed, is_novel)
                VALUES (%s, %s, %s, TRUE)
                ON CONFLICT (thread_id, article_id) DO NOTHING
                """,
                (thread_id, article_id, f"First report from {source}: {title}"),
            )
        return thread_id

    if conn is not None:
        return _run(conn)
    with get_connection(database_url) as c:
        tid = _run(c)
        c.commit()
    return tid


def attach_article_to_thread(
    *,
    thread_id: str,
    article_id: str,
    new_centroid: list[float],
    new_member_count: int,
    what_changed: str,
    is_novel: bool,
    source: str = "",
    database_url: str | None = None,
    conn: Any | None = None,
) -> int:
    """Attach an article to an existing thread; corroboration = DISTINCT outlets in `thread_sources`."""
    lit = _vec_literal(new_centroid)

    def _run(c: Any) -> int:
        with c.cursor() as cur:
            if source:
                cur.execute(
                    """
                    INSERT INTO thread_sources (thread_id, source_name)
                    VALUES (%s, %s)
                    ON CONFLICT (thread_id, source_name) DO NOTHING
                    """,
                    (thread_id, source),
                )
            cur.execute(
                "SELECT COUNT(*)::int AS cnt FROM thread_sources WHERE thread_id = %s",
                (thread_id,),
            )
            distinct_cnt = int(cur.fetchone()["cnt"]) or 1
            cur.execute(
                """
                UPDATE threads
                SET centroid = %s::vector,
                    member_count = %s,
                    source_count = %s,
                    last_update_at = NOW()
                WHERE id = %s
                """,
                (lit, new_member_count, distinct_cnt, thread_id),
            )
            cur.execute("UPDATE articles SET thread_id = %s WHERE id = %s", (thread_id, article_id))
            cur.execute(
                """
                INSERT INTO thread_events (thread_id, article_id, what_changed, is_novel)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (thread_id, article_id) DO UPDATE SET
                    what_changed = EXCLUDED.what_changed,
                    is_novel = EXCLUDED.is_novel
                """,
                (thread_id, article_id, what_changed, is_novel),
            )
        return distinct_cnt

    if conn is not None:
        return _run(conn)
    with get_connection(database_url) as c:
        distinct_cnt = _run(c)
        c.commit()
    return distinct_cnt


def fetch_thread_events(
    thread_id: str,
    database_url: str | None = None,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    sql = "SELECT event_date, what_changed, is_novel FROM thread_events WHERE thread_id = %s ORDER BY event_date ASC"
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(sql, (thread_id,))
            return [dict(r) for r in cur.fetchall()]
    with get_connection(database_url) as c, c.cursor() as cur:
        cur.execute(sql, (thread_id,))
        return [dict(r) for r in cur.fetchall()]


def fetch_artifacts_for_article(article_id: str, database_url: str | None = None) -> list[dict[str, Any]]:
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT kind, url, verified, github_stars, hf_downloads, hf_likes,
                   license, language, latest_release_tag, latest_release_at, stars_delta_24h, stars_delta_7d
            FROM artifacts
            WHERE article_id = %s
            """,
            (article_id,),
        )
        return [dict(r) for r in cur.fetchall()]


def save_signal_and_claims(
    *,
    thread_id: str,
    article_id: str,
    run_date: str,
    score: int,
    label: str,
    components: dict[str, Any],
    rationale: str,
    claims: list[dict[str, Any]],
    database_url: str | None = None,
) -> None:
    """Persist computed Signal Score, thread summary fields, and extracted claims."""
    import json

    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO signal_scores (thread_id, run_date, score, label, components, rationale)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (thread_id, run_date) DO UPDATE SET
                score = EXCLUDED.score,
                label = EXCLUDED.label,
                components = EXCLUDED.components,
                rationale = EXCLUDED.rationale
            """,
            (thread_id, run_date, score, label, json.dumps(components), rationale),
        )
        cur.execute(
            "UPDATE threads SET signal_score = %s, signal_label = %s WHERE id = %s",
            (score, label, thread_id),
        )
        for c in claims:
            cur.execute(
                """
                INSERT INTO claims (thread_id, article_id, claim, claim_type, self_reported, supported_by_primary)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    thread_id,
                    article_id,
                    str(c.get("claim", "")),
                    str(c.get("claim_type", "other")),
                    bool(c.get("self_reported", True)),
                    bool(c.get("supported_by_primary", False)),
                ),
            )
        conn.commit()


def persist_newsletter_run(
    *,
    issue_date: str,
    edition: str,
    persona: str,
    subject: str,
    intro: str,
    html: str,
    text: str,
    status: str,
    prompt_versions: dict[str, str],
    models: dict[str, str],
    overall_score: float,
    heal_iterations: int,
    items: list[dict[str, Any]],
    eval_passed: bool,
    eval_metrics: dict[str, Any],
    llm_calls: int,
    eval_scores: list[dict[str, Any]],
    database_url: str | None = None,
) -> tuple[str, str]:
    """Persist newsletter, newsletter_items, eval_runs, and eval_item_scores in one transaction."""
    import json

    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO newsletters (
                issue_date, edition, persona, subject, intro, html, text, status,
                prompt_versions, models, overall_score, heal_iterations
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
            ON CONFLICT (issue_date, edition, persona) DO UPDATE SET
                subject = EXCLUDED.subject,
                intro = EXCLUDED.intro,
                html = EXCLUDED.html,
                text = EXCLUDED.text,
                status = EXCLUDED.status,
                prompt_versions = EXCLUDED.prompt_versions,
                models = EXCLUDED.models,
                overall_score = EXCLUDED.overall_score,
                heal_iterations = EXCLUDED.heal_iterations
            RETURNING id
            """,
            (
                issue_date,
                edition,
                persona,
                subject,
                intro,
                html,
                text,
                status,
                json.dumps(prompt_versions),
                json.dumps(models),
                overall_score,
                heal_iterations,
            ),
        )
        newsletter_id = str(cur.fetchone()["id"])

        cur.execute("DELETE FROM newsletter_items WHERE newsletter_id = %s", (newsletter_id,))
        for pos, it in enumerate(items, start=1):
            cur.execute(
                """
                INSERT INTO newsletter_items (newsletter_id, thread_id, article_id, section, position, blurb, lens_line, try_it, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    newsletter_id,
                    it.get("thread_id"),
                    it.get("article_id"),
                    str(it.get("category", "Top Stories")),
                    pos,
                    str(it.get("blurb", "")),
                    str(it.get("lens_line", "")),
                    it.get("try_it"),
                    str(it.get("status", "kept")),
                ),
            )

        cur.execute(
            """
            INSERT INTO eval_runs (newsletter_id, run_kind, overall_score, passed, prompt_versions, models, metrics, llm_calls)
            VALUES (%s, 'pipeline', %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)
            RETURNING id
            """,
            (
                newsletter_id,
                overall_score,
                eval_passed,
                json.dumps(prompt_versions),
                json.dumps(models),
                json.dumps(eval_metrics),
                llm_calls,
            ),
        )
        eval_run_id = str(cur.fetchone()["id"])

        for sc in eval_scores:
            cur.execute(
                """
                INSERT INTO eval_item_scores (eval_run_id, article_id, check_name, score, passed, judge_reasoning, failure_tags, iteration)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    eval_run_id,
                    sc.get("article_id"),
                    str(sc.get("check_name", "judge")),
                    sc.get("score"),
                    bool(sc.get("passed", False)),
                    str(sc.get("judge_reasoning", "")),
                    list(sc.get("failure_tags", [])),
                    int(sc.get("iteration", 0)),
                ),
            )
        conn.commit()
    return newsletter_id, eval_run_id


def fetch_active_subscribers_for_edition(
    edition: str,
    database_url: str | None = None,
) -> list[dict[str, Any]]:
    """Return active, non-paused subscribers whose frequency matches `edition` (uses token_version, never legacy token)."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, email, persona, stack_tags, frequency, format, token_version
            FROM subscribers
            WHERE status = 'active'
              AND (paused_until IS NULL OR paused_until < NOW())
              AND (
                    (%s = 'daily' AND frequency = 'daily')
                 OR (%s = 'weekly' AND frequency IN ('daily', 'weekly'))
              )
            ORDER BY created_at ASC
            """,
            (edition, edition),
        )
        return [dict(r) for r in cur.fetchall()]


def fetch_suppressed_emails(database_url: str | None = None) -> set[str]:
    """Return lowercased suppressed addresses from the `suppressions` table."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute("SELECT email FROM suppressions")
        return {str(r["email"]).strip().lower() for r in cur.fetchall()}


def update_newsletter_status(
    newsletter_id: str,
    status: str,
    database_url: str | None = None,
) -> None:
    """Update newsletter delivery status (`sent`, `failed`, `draft`, `held`)."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        if status == "sent":
            cur.execute(
                "UPDATE newsletters SET status = 'sent', sent_at = NOW() WHERE id = %s",
                (newsletter_id,),
            )
        else:
            cur.execute(
                "UPDATE newsletters SET status = %s WHERE id = %s",
                (newsletter_id,),
            )
        conn.commit()


def fetch_already_sent_ids(newsletter_id: str, database_url: str | None = None) -> set[str]:
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT subscriber_id FROM send_log WHERE newsletter_id = %s AND status = 'sent'",
            (newsletter_id,),
        )
        return {str(r["subscriber_id"]) for r in cur.fetchall()}


def record_send_log(
    newsletter_id: str,
    records: list[dict[str, str]],
    database_url: str | None = None,
) -> None:
    if not records:
        return
    with get_connection(database_url) as conn, conn.cursor() as cur:
        for r in records:
            cur.execute(
                """
                INSERT INTO send_log (newsletter_id, subscriber_id, status, error, sent_at)
                VALUES (%s, %s, %s, %s, NOW())
                ON CONFLICT (newsletter_id, subscriber_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    error = EXCLUDED.error,
                    sent_at = NOW()
                """,
                (newsletter_id, r["subscriber_id"], r["status"], r.get("error") or None),
            )
        conn.commit()


def fetch_recent_promises(limit: int = 5, database_url: str | None = None) -> list[dict[str, Any]]:
    """Fetch real promises from the Promise Ledger for inclusion in the daily email strip."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT entity, promise, due_estimate, made_at, status
            FROM promises
            ORDER BY CASE status WHEN 'overdue' THEN 0 WHEN 'kept' THEN 1 ELSE 2 END,
                     made_at DESC
            LIMIT %s
            """,
            (limit,),
        )
        return [
            {
                "entity": str(r["entity"]),
                "promise": str(r["promise"]),
                "due_estimate": str(r["due_estimate"]) if r.get("due_estimate") else None,
                "made_at": str(r["made_at"])[:10] if r.get("made_at") else None,
                "status": str(r["status"]),
            }
            for r in cur.fetchall()
        ]


def fetch_weekly_intelligence(database_url: str | None = None) -> dict[str, Any]:
    """Query real hindsight (7/30d), promise ledger, and top threads for weekly edition."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT h.thread_id, t.title, t.signal_score AS launch_score, h.hindsight_score, h.horizon_days
            FROM hindsight h
            JOIN threads t ON t.id = h.thread_id
            WHERE h.horizon_days IN (7, 30)
            ORDER BY h.measured_at DESC
            LIMIT 30
            """
        )
        hindsight_rows = [dict(r) for r in cur.fetchall()]

        cur.execute(
            "SELECT id, entity, promise, made_at, due_estimate, status, evidence_article_id FROM promises ORDER BY made_at DESC LIMIT 50"
        )
        promise_rows = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT id, title, signal_score, signal_label, source_count
            FROM threads
            WHERE last_update_at >= NOW() - INTERVAL '7 days'
            ORDER BY signal_score DESC, source_count DESC
            LIMIT 10
            """
        )
        top_threads = [dict(r) for r in cur.fetchall()]

    return {
        "hindsight": hindsight_rows,
        "promises": promise_rows,
        "top_threads": top_threads,
    }


def fetch_improver_history(days: int = 28, database_url: str | None = None) -> dict[str, Any]:
    """Query real 4-week eval items, source health, feedback, and hindsight pairs."""
    with get_connection(database_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT check_name, score, passed, failure_tags
            FROM eval_item_scores
            WHERE created_at >= NOW() - make_interval(days => %s)
            """,
            (days,),
        )
        eval_items = [dict(r) for r in cur.fetchall()]

        cur.execute("SELECT source_name, status, consecutive_failures FROM source_health")
        source_health = [dict(r) for r in cur.fetchall()]

        cur.execute(
            """
            SELECT t.signal_score, h.hindsight_score
            FROM hindsight h
            JOIN threads t ON t.id = h.thread_id
            WHERE h.measured_at >= NOW() - make_interval(days => %s)
            """,
            (days,),
        )
        hindsight_pairs = [(float(r["signal_score"]), float(r["hindsight_score"])) for r in cur.fetchall()]

        cur.execute(
            "SELECT vote, comment FROM reader_feedback WHERE created_at >= NOW() - make_interval(days => %s)",
            (days,),
        )
        reader_feedback = [dict(r) for r in cur.fetchall()]

    return {
        "eval_items": eval_items,
        "source_health": source_health,
        "hindsight_pairs": hindsight_pairs,
        "reader_feedback": reader_feedback,
    }
