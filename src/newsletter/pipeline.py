"""Real end-to-end daily pipeline orchestration: DB -> extract -> embed/thread -> signal -> write -> eval/heal -> persist -> send."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from newsletter.config import (
    get_settings,
    load_personas_config,
    load_signal_config,
    load_thresholds_config,
)
from newsletter.deliver.smtp_sender import SMTPSender, send_to_subscribers
from newsletter.deliver.variants import build_all_persona_variants
from newsletter.enrich.primary_sources import is_primary_source
from newsletter.evals.heal import heal_issue
from newsletter.evals.judge import judge_items_batch
from newsletter.evals.scorecard import build_scorecard_data
from newsletter.ingest.extract import fetch_and_extract
from newsletter.ingest.robots import RobotsChecker
from newsletter.llm.chains import (
    edit_newsletter_issue,
    generate_role_lenses,
    rank_articles_batch,
    write_items_batch,
    write_newsletter_item,
)
from newsletter.llm.client import LLMClient
from newsletter.llm.prompts import get_active_prompt, get_active_versions
from newsletter.llm.router import ModelRouter
from newsletter.llm.schemas import WrittenItem
from newsletter.rag.embeddings import (
    Embedder,
    article_embedding_text,
    build_google_embedder,
    running_mean_vector,
)
from newsletter.rag.novelty import check_article_novelty
from newsletter.render.render import (
    _receipt_label,
    estimate_reading_minutes,
    render_daily_issue,
)
from newsletter.render.site import write_issue_json
from newsletter.signal.evidence import extract_signal_evidence_batch
from newsletter.signal.score import classify_source_type, compute_impact_score, compute_signal_score
from newsletter.store.repositories import (
    attach_article_to_thread,
    count_articles_in_window,
    create_thread_with_article,
    fetch_active_subscribers_for_edition,
    fetch_already_sent_ids,
    fetch_artifacts_for_article,
    fetch_recent_articles,
    fetch_recent_promises,
    fetch_suppressed_emails,
    fetch_thread_events,
    parse_vec_literal,
    persist_newsletter_run,
    record_send_log,
    save_signal_and_claims,
    update_newsletter_status,
)

logger = logging.getLogger(__name__)


def write_job_summary(summary_md: str) -> None:
    """Append run metrics to GITHUB_STEP_SUMMARY when running in GitHub Actions."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as fh:
            fh.write(summary_md + "\n")


def _revise_with_reviser(item: dict[str, Any], reason: str, llm: LLMClient) -> dict[str, Any]:
    """Call the configured `reviser` role using `prompts/revise.v1.yaml` and exact failure reasons."""
    prompt = get_active_prompt("revise")
    import json

    artifacts = [a for a in item.get("artifacts", []) if a.get("verified")]
    user_msg = prompt.user.format(
        original_json=json.dumps(
            {"title": item.get("title", ""), "blurb": item.get("blurb", ""), "try_it": item.get("try_it")},
            indent=2,
        ),
        feedback=reason,
        artifacts="\n".join(f"- [{a.get('kind')}] {a.get('url')}" for a in artifacts) or "None verified.",
        source_text=str(item.get("source_text") or item.get("content") or item.get("summary_raw") or "")[:3500],
    )
    revised = llm.invoke_structured(role="reviser", system=prompt.system, user=user_msg, schema=WrittenItem)
    updated = dict(item)
    updated["title"] = revised.title
    updated["blurb"] = revised.blurb
    updated["try_it"] = revised.try_it
    if revised.receipt_urls:
        updated["receipt_urls"] = revised.receipt_urls
    return updated


def pre_filter_candidates(
    articles: list[dict[str, Any]],
    primary_domains: list[str],
    *,
    limit: int = 20,
    max_repo_model: int = 4,
) -> list[dict[str, Any]]:
    """Balanced deterministic triage (0 LLM calls): NO flat github bonus, round-robin by source type."""
    _ = primary_domains  # intentionally no flat github.com domain bonus
    bucket_order = ("lab", "research", "news", "hn", "release", "repo", "model")
    buckets: dict[str, list[dict[str, Any]]] = {k: [] for k in bucket_order}

    for art in articles:
        stype = classify_source_type(str(art.get("source", "")), str(art.get("url", "")))
        buckets.setdefault(stype, []).append(art)

    def _recency_key(a: dict[str, Any]) -> tuple[str, int]:
        pub = str(a.get("published_at") or a.get("created_at") or "")
        return (pub, len(str(a.get("summary_raw", ""))))

    for k in buckets:
        buckets[k].sort(key=_recency_key, reverse=True)

    selected: list[dict[str, Any]] = []
    repo_model_used = 0
    while len(selected) < limit:
        added_any = False
        for k in bucket_order:
            if not buckets.get(k) or len(selected) >= limit:
                continue
            if k in ("repo", "model") and repo_model_used >= max_repo_model:
                continue
            selected.append(buckets[k].pop(0))
            if k in ("repo", "model"):
                repo_model_used += 1
            added_any = True
        if not added_any:
            break
    return selected


def select_diverse_top_items(
    candidates: list[dict[str, Any]],
    *,
    max_items: int = 7,
    per_category_cap: int = 3,
    repo_model_cap: int = 2,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select top items ranked by Impact Score with category/repo caps & >=1 lab item when available."""
    ranked = sorted(
        candidates,
        key=lambda a: (int(a.get("impact_score", 0)), int(a.get("relevance_score", 0))),
        reverse=True,
    )
    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    cat_counts: dict[str, int] = {}
    repo_model_count = 0

    def _aid(a: dict[str, Any]) -> str:
        return str(a.get("id") or a.get("article_id") or a.get("url") or "")

    def _try_add(art: dict[str, Any]) -> bool:
        nonlocal repo_model_count
        aid = _aid(art)
        if aid in selected_ids:
            return False
        cat = str(art.get("category") or "Models & Tools")
        if cat_counts.get(cat, 0) >= per_category_cap:
            return False
        stype = classify_source_type(str(art.get("source", "")), str(art.get("url", "")))
        if stype in ("repo", "model") and repo_model_count >= repo_model_cap:
            return False
        selected.append(art)
        selected_ids.add(aid)
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
        if stype in ("repo", "model"):
            repo_model_count += 1
        return True

    # Guarantee at least 1 lab/official-blog item when available.
    for art in ranked:
        if classify_source_type(str(art.get("source", "")), str(art.get("url", ""))) == "lab":
            _try_add(art)
            break

    for art in ranked:
        if len(selected) >= max_items:
            break
        _try_add(art)

    backups = [a for a in ranked if _aid(a) not in selected_ids]
    return selected, backups


def run_daily_pipeline(
    *,
    items: list[dict[str, Any]],
    subscribers: list[dict[str, Any]] | None = None,
    dry_run: bool = True,
    issue_date: str | None = None,
    client: LLMClient | None = None,
    persist: bool = False,
    stories_considered: int | None = None,
    per_source_counts: dict[str, int] | None = None,
    backup_pool: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute batched write -> lenses -> edit -> eval/heal -> render -> persist -> optional send."""
    settings = client.settings if client is not None else get_settings()
    date_str = issue_date or datetime.now(UTC).strftime("%Y-%m-%d")
    llm = client or LLMClient(settings=settings)
    router = ModelRouter.from_yaml(settings.config_dir)

    # 1. Batched write (1 call for all top items instead of 7-10 separate calls!)
    selected = items[: settings.max_items]
    drafted: list[dict[str, Any]] = []
    if selected:
        try:
            batch_out = write_items_batch(selected, client=llm)
            written_map = {e.article_id: e for e in batch_out.items}
            for raw in selected:
                aid = str(raw.get("article_id", raw.get("id", "")))
                w = written_map.get(aid)
                merged = dict(raw)
                if w is not None:
                    merged.update(
                        {
                            "article_id": aid,
                            "title": w.title,
                            "blurb": w.blurb,
                            "try_it": w.try_it,
                            "receipt_urls": w.receipt_urls or raw.get("receipt_urls", []),
                        }
                    )
                else:
                    merged["article_id"] = aid
                    merged.setdefault("blurb", str(raw.get("summary_raw", ""))[:400])
                    merged.setdefault("receipt_urls", raw.get("receipt_urls", []))
                drafted.append(merged)
        except Exception as exc:
            logger.warning("Batched write failed (%s); falling back to per-item write.", exc)
            for raw in selected:
                written = write_newsletter_item(raw, client=llm)
                merged = dict(raw)
                merged.update(
                    {
                        "article_id": str(raw.get("article_id", raw.get("id", ""))),
                        "title": written.title,
                        "blurb": written.blurb,
                        "try_it": written.try_it,
                        "receipt_urls": written.receipt_urls or raw.get("receipt_urls", []),
                    }
                )
                drafted.append(merged)

    # 2. Role lenses (gracefully skip under budget pressure)
    if drafted and not llm.tracker.should_skip_optional("lens"):
        lens_out = generate_role_lenses(drafted, client=llm)
        lens_map = {entry.article_id: entry.lenses for entry in lens_out.items}
        for it in drafted:
            it["lenses"] = lens_map.get(it["article_id"], {})

    # 3. Editor copy (with glance_items & by_the_numbers)
    editor_out = edit_newsletter_issue(date_str, drafted, client=llm)
    read_one = next((x for x in drafted if x["article_id"] == editor_out.read_one_article_id), drafted[0] if drafted else {})
    issue: dict[str, Any] = {
        "issue_date": date_str,
        "issue_number": editor_out.issue_number,
        "subject": editor_out.subject,
        "masthead_headline": editor_out.masthead_headline or editor_out.subject,
        "preheader": editor_out.preheader or editor_out.intro,
        "intro": editor_out.intro,
        "tldr": editor_out.tldr,
        "read_one_title": read_one.get("title", ""),
        "read_one_reason": editor_out.read_one_reason,
        "stats": [s.model_dump() for s in (editor_out.by_the_numbers or editor_out.stats)],
        "items": drafted,
    }

    # 4. Eval + auto-heal using the real `reviser` role and remaining candidates as backup_pool
    outcome = heal_issue(
        issue,
        judge_fn=lambda batch: judge_items_batch(batch, client=llm, use_judge_2=bool(settings.groq_api_key)),
        revise_fn=lambda it, reason: _revise_with_reviser(it, reason, llm),
        backup_pool=backup_pool,
        min_items=settings.min_items,
        max_iterations=settings.heal_max_iterations,
    )
    issue["items"] = outcome.kept_items
    issue["dropped_count"] = len(outcome.dropped_items)

    promises_list = list(issue.get("promises") or [])
    if persist and settings.database_url and not promises_list:
        try:
            promises_list = fetch_recent_promises(limit=4)
        except Exception:
            promises_list = []
    issue["promises"] = promises_list

    # 5. Render variants + scorecard
    variants = build_all_persona_variants(issue)
    rendered_variants: dict[str, tuple[str, str, str]] = {}
    personas_meta = load_personas_config(settings.config_dir).get("personas", {})
    for key, var in variants.items():
        var["persona_label"] = str(personas_meta.get(key, {}).get("label", key.title()))
        html_out, text_out = render_daily_issue(var, inline_css=True)
        rendered_variants[key] = (str(var["subject"]), html_out, text_out)

    models_map = router.active_model_map()
    prompts_map = get_active_versions(settings.prompts_dir)
    considered_total = stories_considered if stories_considered is not None else len(items)
    card = build_scorecard_data(
        issue_date=date_str,
        product_name=settings.product_name,
        stories_considered=considered_total,
        per_source_counts=per_source_counts,
        outcome=outcome,
        models=models_map,
        prompt_versions=prompts_map,
    )

    def _build_repo_meta(it: dict[str, Any]) -> dict[str, Any] | None:
        if isinstance(it.get("repo_meta"), dict):
            return dict(it["repo_meta"])
        for a in it.get("artifacts", []):
            if a.get("kind") == "repo" and a.get("verified") and "github.com/" in str(a.get("url", "")):
                parts = str(a["url"]).split("github.com/", 1)[1].strip("/").split("/")
                if len(parts) >= 2:
                    return {
                        "full_name": f"{parts[0]}/{parts[1]}",
                        "stars": a.get("github_stars"),
                        "stars_delta_24h": a.get("stars_delta_24h"),
                        "stars_delta_7d": a.get("stars_delta_7d"),
                        "license": a.get("license"),
                        "language": a.get("language"),
                        "latest_release_tag": a.get("latest_release_tag"),
                        "latest_release_at": str(a["latest_release_at"]) if a.get("latest_release_at") else None,
                    }
        return None

    write_issue_json(
        settings.site_dir,
        issue_date=date_str,
        issue_number=int(issue.get("issue_number", 1)),
        subject=str(issue.get("subject", "")),
        preheader=str(issue.get("preheader", "")),
        headline=str(issue.get("masthead_headline") or issue["subject"]),
        intro=str(issue.get("intro", "")),
        tldr=list(issue.get("tldr", [])),
        read_one_title=str(issue.get("read_one_title", "")),
        read_one_reason=str(issue.get("read_one_reason", "")),
        glance_items=[g.model_dump() for g in editor_out.glance_items],
        by_the_numbers=list(issue.get("stats", [])) if len(issue.get("stats", [])) == 3 else [],
        quick_hits=list(issue.get("quick_hits", [])),
        promises=promises_list,
        read_minutes=estimate_reading_minutes(issue),
        verified_count=sum(
            1
            for it in outcome.kept_items
            if "shipped" in str(it.get("signal_label", "")).lower()
            or "research" in str(it.get("signal_label", "")).lower()
        ),
        self_reported_count=int(issue.get("self_reported_count", 0)),
        rumor_count=sum(
            1 for it in outcome.kept_items if "rumor" in str(it.get("signal_label", "")).lower()
        ),
        dropped_count=len(outcome.dropped_items),
        stories=[
            {
                "id": str(it.get("article_id", "")),
                "title": str(it.get("title", "")),
                "url": str(it.get("url", "")),
                "source": str(it.get("source", "")),
                "category": str(it.get("category", "Models & Tools")),
                "signalScore": int(it.get("signal_score", 0)),
                "impactScore": int(it.get("impact_score", 0)),
                "signalLabel": str(it.get("signal_label", "Single-source / rumor")),
                "blurb": str(it.get("blurb", "")),
                "lenses": dict(it.get("lenses") or {}),
                "lensEngineer": str((it.get("lenses") or {}).get("engineer", "")),
                "receipts": [
                    {"label": _receipt_label(str(u), i + 1), "url": str(u)}
                    for i, u in enumerate(it.get("receipt_urls", []))
                ],
                "repoMeta": _build_repo_meta(it),
                "artifacts": [
                    {"kind": a.get("kind"), "url": a.get("url"), "verified": bool(a.get("verified"))}
                    for a in it.get("artifacts", [])
                    if a.get("verified")
                ],
                "tryIt": it.get("try_it"),
                "updateSince": it.get("update_since"),
            }
            for it in outcome.kept_items
        ],
        rejected_claims=[
            {
                "source": str(d.get("source", "Unknown")),
                "claim": str(d.get("title", "")),
                "reason": str(d.get("drop_reason", "Failed quality gate")),
                "tag": "REJECTED BY GATE",
            }
            for d in outcome.dropped_items
        ],
        scorecard=card,
    )

    # 6. Persist to Postgres if enabled
    newsletter_id: str | None = None
    if persist and settings.database_url:
        eval_scores = [
            {
                "article_id": aid,
                "check_name": "judge",
                "score": sc.faithfulness,
                "passed": sc.faithfulness >= 4 and sc.signal_honesty >= 4,
                "judge_reasoning": sc.faithfulness_reasoning,
                "failure_tags": list(sc.failure_tags),
                "iteration": outcome.iterations_used,
            }
            for aid, sc in outcome.scores_by_id.items()
        ]
        newsletter_id, _eval_run_id = persist_newsletter_run(
            issue_date=date_str,
            edition="daily",
            persona="default",
            subject=issue["subject"],
            intro=issue["intro"],
            html=rendered_variants["default"][1],
            text=rendered_variants["default"][2],
            status="held" if outcome.status != "ready" else "draft",
            prompt_versions=prompts_map,
            models=models_map,
            overall_score=outcome.overall_score,
            heal_iterations=outcome.iterations_used,
            items=outcome.kept_items,
            eval_passed=(outcome.status == "ready"),
            eval_metrics=card,
            llm_calls=llm.tracker.total_calls,
            eval_scores=eval_scores,
        )

    # 7. Deliver idempotently only if passed gate and SEND_ENABLED=true and not dry_run
    send_results: list[dict[str, str]] = []
    if outcome.status == "ready" and subscribers and not dry_run and settings.send_enabled:
        already_sent = fetch_already_sent_ids(newsletter_id) if newsletter_id else set()
        suppressed = fetch_suppressed_emails() if (persist and settings.database_url) else set()
        send_results = send_to_subscribers(
            sender=SMTPSender(settings),
            subscribers=subscribers,
            render_for_persona=rendered_variants,
            from_email=f"{settings.product_name} <{settings.from_email}>",
            already_sent_ids=already_sent,
            suppressed_emails=suppressed,
            daily_limit=settings.daily_send_limit,
            send_enabled=True,
            site_base_url=settings.site_base_url,
            edge_unsubscribe_base_url=settings.edge_unsubscribe_base_url,
            unsubscribe_mailto=settings.unsubscribe_mailto or settings.from_email,
            manage_token_secret=settings.manage_token_secret,
            issue_date=date_str,
        )
        if newsletter_id:
            record_send_log(newsletter_id, send_results)
            sent_ok = sum(1 for r in send_results if r["status"] == "sent")
            failed_n = sum(1 for r in send_results if r["status"] == "failed")
            if sent_ok > 0:
                update_newsletter_status(newsletter_id, "sent")
            elif failed_n > 0:
                update_newsletter_status(newsletter_id, "failed")

    usage = llm.tracker.summary()
    total_in = sum(v["input_tokens"] for v in usage["by_role"].values())
    total_out = sum(v["output_tokens"] for v in usage["by_role"].values())
    total_cached = sum(v["cached_tokens"] for v in usage["by_role"].values())
    summary_md = (
        f"## {settings.product_name} Daily Run ({date_str})\n"
        f"- **Status:** `{outcome.status}`\n"
        f"- **Published items:** {len(outcome.kept_items)} | **Dropped:** {len(outcome.dropped_items)}\n"
        f"- **Overall score:** {outcome.overall_score}/5 | **Heal iterations:** {outcome.iterations_used}\n"
        f"- **LLM calls:** {usage['total_calls']}/{usage['max_calls']} | **By model:** `{usage['by_model']}`\n"
        f"- **Tokens:** in={total_in:,} | out={total_out:,} | cached={total_cached:,}\n"
    )
    write_job_summary(summary_md)
    return {
        "status": outcome.status,
        "issue_date": date_str,
        "newsletter_id": newsletter_id,
        "overall_score": outcome.overall_score,
        "llm_calls": llm.tracker.total_calls,
        "send_results": send_results,
    }


def run_daily_from_db(
    *,
    dry_run: bool = True,
    limit: int = 40,
    client: LLMClient | None = None,
    embedder: Embedder | None = None,
) -> dict[str, Any]:
    """Full real daily pipeline starting from recent Postgres articles."""
    settings = get_settings()
    signal_cfg = load_signal_config(settings.config_dir)
    thresholds_cfg = load_thresholds_config(settings.config_dir)
    pipe_cfg = thresholds_cfg.get("pipeline", {})
    primary_domains = list(signal_cfg.get("primary_domains", []))
    per_source_cap = int(pipe_cfg.get("per_source_cap", 3))
    per_category_cap = int(pipe_cfg.get("per_category_cap", 3))
    repo_model_cap = int(pipe_cfg.get("repo_model_cap", 2))
    date_str = datetime.now(UTC).strftime("%Y-%m-%d")
    llm = client or LLMClient(settings=settings)
    emb_client = embedder or build_google_embedder(settings, task_type="clustering")
    robots = RobotsChecker(settings.bot_user_agent)

    total_in_window, per_source_counts = count_articles_in_window(lookback_hours=settings.lookback_hours)
    articles = fetch_recent_articles(
        limit=limit,
        lookback_hours=settings.lookback_hours,
        per_source_limit=max(per_source_cap, 4),
        exclude_used=True,
    )
    if not articles:
        raise RuntimeError("No unused recent articles found in Postgres within lookback window. Run `newsletter ingest` first.")

    # 1. Full-text extract (respecting robots.txt) + prepare embedding inputs
    for art in articles:
        if not art.get("content"):
            text, _links = fetch_and_extract(
                str(art["url"]), user_agent=settings.bot_user_agent, robots=robots
            )
            if text:
                art["content"] = text

    emb_texts = [
        article_embedding_text(str(a.get("title", "")), str(a.get("summary_raw", "")), str(a.get("content", "")))
        for a in articles
    ]
    # Never store hash-fallback vectors in threads.centroid; skip clustering if embeddings fail.
    embeddings_ok = True
    vectors: list[list[float]] = []
    try:
        vectors = emb_client.embed_documents(emb_texts)
    except Exception as exc:
        embeddings_ok = False
        logger.warning("Embedding API failed (%s); skipping thread clustering for this run (no hash vectors stored).", exc)

    # 2. Cluster into threads via pgvector HNSW (dry_run rolls back ALL thread/signal writes!)
    from newsletter.store.db import get_connection
    from newsletter.store.repositories import find_nearest_thread

    novel_candidates: list[dict[str, Any]] = []
    if not embeddings_ok:
        novel_candidates = [art for art in articles if not art.get("thread_id")]
        for art in novel_candidates:
            art["is_novel"] = True
            art["source_count"] = 1
    else:
        with get_connection(settings.database_url) as tx_conn:
            try:
                for art, vec in zip(articles, vectors, strict=True):
                    if art.get("thread_id"):
                        continue
                    aid = str(art["id"])
                    src_name = str(art["source"])
                    nearest = find_nearest_thread(vec, window_days=30, conn=tx_conn)
                    if nearest and float(nearest["similarity"]) >= settings.thread_threshold:
                        tid = str(nearest["id"])
                        sim = float(nearest["similarity"])
                        if sim >= 0.96:
                            what_changed = "Near-identical follow-up skipped deterministically."
                            is_novel = False
                        else:
                            prior_events = fetch_thread_events(tid, conn=tx_conn)
                            nov = check_article_novelty(
                                thread_title=str(nearest["title"]),
                                prior_events=prior_events,
                                article_title=str(art["title"]),
                                article_source=src_name,
                                article_date=date_str,
                                article_text=str(art.get("content") or art.get("summary_raw") or ""),
                                client=llm,
                            )
                            what_changed = nov.what_changed
                            is_novel = nov.is_novel
                        prev_centroid = parse_vec_literal(nearest.get("centroid_text"))
                        prev_count = int(nearest.get("member_count") or 1)
                        new_centroid = running_mean_vector(prev_centroid, prev_count, vec) if prev_centroid else vec
                        distinct_sources = attach_article_to_thread(
                            thread_id=tid,
                            article_id=aid,
                            new_centroid=new_centroid,
                            new_member_count=prev_count + 1,
                            what_changed=what_changed,
                            is_novel=is_novel,
                            source=src_name,
                            conn=tx_conn,
                        )
                        art["thread_id"] = tid
                        art["is_novel"] = is_novel
                        art["source_count"] = distinct_sources
                        if is_novel:
                            novel_candidates.append(art)
                    else:
                        tid = create_thread_with_article(
                            article_id=aid,
                            title=str(art["title"]),
                            embedding=vec,
                            source=src_name,
                            conn=tx_conn,
                        )
                        art["thread_id"] = tid
                        art["is_novel"] = True
                        art["source_count"] = 1
                        novel_candidates.append(art)
                if dry_run:
                    tx_conn.rollback()
                else:
                    tx_conn.commit()
            except Exception:
                tx_conn.rollback()
                raise

    # 3. Balanced deterministic pre-filter (0 LLM calls) -> 1 compact ranking call -> split Impact/Signal
    novel_candidates = pre_filter_candidates(novel_candidates, primary_domains, limit=20)
    ranked_map: dict[str, tuple[int, str]] = {}
    if novel_candidates:
        ranked_out = rank_articles_batch(novel_candidates, client=llm)
        for r in ranked_out.items:
            ranked_map[r.article_id] = (r.relevance_score, r.category)

    for art in novel_candidates:
        aid = str(art["id"])
        score, cat = ranked_map.get(aid, (5, "Models & Tools"))
        art["relevance_score"] = score
        art["category"] = cat
        arts = fetch_artifacts_for_article(aid)
        art["artifacts"] = arts
        max_star_delta = max(
            (int(a.get("stars_delta_7d") or a.get("stars_delta_24h") or 0) for a in arts),
            default=0,
        )
        max_hf_likes = max((int(a.get("hf_likes") or 0) for a in arts), default=0)
        art["impact_score"] = compute_impact_score(
            source=str(art.get("source", "")),
            url=str(art.get("url", "")),
            distinct_sources=int(art.get("source_count", 1)),
            stars_delta=max_star_delta,
            hf_likes=max_hf_likes,
            published_at=art.get("published_at"),
            lookback_hours=settings.lookback_hours,
            signal_cfg=signal_cfg,
        )

    top_items, backup_candidates = select_diverse_top_items(
        novel_candidates,
        max_items=settings.max_items,
        per_category_cap=per_category_cap,
        repo_model_cap=repo_model_cap,
    )

    # 4. Batched claim/evidence extraction (1 call for ALL top items instead of 7-10!)
    artifacts_by_id: dict[str, list[dict[str, Any]]] = {
        str(art["id"]): list(art.get("artifacts", [])) for art in top_items
    }

    ev_map: dict[str, Any] = {}
    if top_items:
        ev_batch = extract_signal_evidence_batch(top_items, client=llm)
        ev_map = {e.article_id: e for e in ev_batch.items}

    enriched_items: list[dict[str, Any]] = []
    for art in top_items:
        aid = str(art["id"])
        tid = str(art.get("thread_id") or "")
        artifacts = artifacts_by_id[aid]
        ev = ev_map.get(aid)
        has_primary = is_primary_source(str(art["url"]), primary_domains) or any(
            is_primary_source(str(a["url"]), primary_domains) for a in artifacts
        )
        sig = compute_signal_score(
            has_primary_source=has_primary,
            verified_artifacts=artifacts,
            distinct_sources=int(art.get("source_count", 1)),
            third_party_benchmark=bool(ev.third_party_benchmark) if ev else False,
            available_now=bool(ev.available_now) if ev else False,
            hype_phrase_count=int(ev.hype_phrase_count) if ev else 0,
            rationale=str(ev.rationale) if ev else "",
            signal_cfg=signal_cfg,
        )
        if not dry_run and art.get("thread_id"):
            save_signal_and_claims(
                thread_id=tid,
                article_id=aid,
                run_date=date_str,
                score=sig.score,
                label=sig.label,
                components=sig.components,
                rationale=sig.rationale,
                claims=[c.model_dump() for c in ev.claims] if ev else [],
            )
        art["signal_score"] = sig.score
        art["signal_label"] = sig.label
        art["receipt_urls"] = [str(a["url"]) for a in artifacts if a.get("verified")]
        art["source_text"] = str(art.get("content") or art.get("summary_raw") or "")
        enriched_items.append(art)

    subscribers = fetch_active_subscribers_for_edition("daily") if not dry_run else []
    return run_daily_pipeline(
        items=enriched_items,
        subscribers=subscribers,
        dry_run=dry_run,
        issue_date=date_str,
        client=llm,
        persist=True,
        stories_considered=total_in_window or len(articles),
        per_source_counts=per_source_counts,
        backup_pool=backup_candidates,
    )
