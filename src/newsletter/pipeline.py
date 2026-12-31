"""Real end-to-end daily pipeline orchestration: DB -> extract -> embed/thread -> signal -> write -> eval/heal -> persist -> send."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from newsletter.config import get_settings, load_personas_config, load_signal_config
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
    fallback_hash_embedding,
    running_mean_vector,
)
from newsletter.rag.novelty import check_article_novelty
from newsletter.render.render import estimate_reading_minutes, render_daily_issue
from newsletter.render.site import write_issue_json
from newsletter.signal.evidence import extract_signal_evidence_batch
from newsletter.signal.score import compute_signal_score
from newsletter.store.repositories import (
    attach_article_to_thread,
    create_thread_with_article,
    fetch_active_subscribers_for_edition,
    fetch_already_sent_ids,
    fetch_artifacts_for_article,
    fetch_recent_articles,
    fetch_thread_events,
    parse_vec_literal,
    persist_newsletter_run,
    record_send_log,
    save_signal_and_claims,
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
) -> list[dict[str, Any]]:
    """Deterministic Python triage (0 LLM calls) picking the highest-value candidates before ranking."""
    def _heuristic(art: dict[str, Any]) -> tuple[int, int]:
        url = str(art.get("url", ""))
        primary_bonus = 2 if is_primary_source(url, primary_domains) else 0
        summary_len = len(str(art.get("summary_raw", "")))
        return (primary_bonus, summary_len)

    return sorted(articles, key=_heuristic, reverse=True)[:limit]


def run_daily_pipeline(
    *,
    items: list[dict[str, Any]],
    subscribers: list[dict[str, Any]] | None = None,
    dry_run: bool = True,
    issue_date: str | None = None,
    client: LLMClient | None = None,
    persist: bool = False,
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

    # 4. Eval + auto-heal using the real `reviser` role
    outcome = heal_issue(
        issue,
        judge_fn=lambda batch: judge_items_batch(batch, client=llm, use_judge_2=bool(settings.groq_api_key)),
        revise_fn=lambda it, reason: _revise_with_reviser(it, reason, llm),
        min_items=settings.min_items,
        max_iterations=settings.heal_max_iterations,
    )
    issue["items"] = outcome.kept_items
    issue["dropped_count"] = len(outcome.dropped_items)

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
    card = build_scorecard_data(
        issue_date=date_str,
        product_name=settings.product_name,
        stories_considered=len(items),
        outcome=outcome,
        models=models_map,
        prompt_versions=prompts_map,
    )
    write_issue_json(
        settings.site_dir,
        issue_date=date_str,
        issue_number=int(issue.get("issue_number", 1)),
        headline=str(issue.get("masthead_headline") or issue["subject"]),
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
                "category": str(it.get("category", "Models & Tools")),
                "signalScore": int(it.get("signal_score", 0)),
                "signalLabel": str(it.get("signal_label", "Single-source / rumor")),
                "blurb": str(it.get("blurb", "")),
                "lensEngineer": str((it.get("lenses") or {}).get("engineer", "")),
                "receipts": [{"label": "Source", "url": str(u)} for u in it.get("receipt_urls", [])],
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
            status="sent" if (outcome.status == "ready" and not dry_run and settings.send_enabled) else ("held" if outcome.status != "ready" else "draft"),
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
        send_results = send_to_subscribers(
            sender=SMTPSender(settings),
            subscribers=subscribers,
            render_for_persona=rendered_variants,
            from_email=f"{settings.product_name} <{settings.from_email}>",
            already_sent_ids=already_sent,
            daily_limit=settings.daily_send_limit,
            send_enabled=True,
            site_base_url=settings.site_base_url,
        )
        if newsletter_id:
            record_send_log(newsletter_id, send_results)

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
    primary_domains = list(signal_cfg.get("primary_domains", []))
    date_str = datetime.now(UTC).strftime("%Y-%m-%d")
    llm = client or LLMClient(settings=settings)
    emb_client = embedder or build_google_embedder(settings, task_type="retrieval_document")
    robots = RobotsChecker(settings.bot_user_agent)

    articles = fetch_recent_articles(limit=limit)
    if not articles:
        raise RuntimeError("No articles found in Postgres. Run `newsletter ingest` first.")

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
    try:
        vectors = emb_client.embed_documents(emb_texts)
    except Exception as exc:
        logger.warning("Embedding API failed (%s); falling back to hash embeddings.", exc)
        vectors = [fallback_hash_embedding(t, settings.embedding_dimensions) for t in emb_texts]

    # 2. Cluster into threads via pgvector HNSW + running-mean centroid + novelty check
    from newsletter.store.repositories import find_nearest_thread

    novel_candidates: list[dict[str, Any]] = []
    for art, vec in zip(articles, vectors, strict=True):
        aid = str(art["id"])
        nearest = find_nearest_thread(vec, window_days=30)
        if nearest and float(nearest["similarity"]) >= settings.thread_threshold:
            tid = str(nearest["id"])
            sim = float(nearest["similarity"])
            if sim >= 0.96:
                # Deterministic fast-path: near-identical duplicate costs 0 LLM calls.
                what_changed = "Near-identical follow-up skipped deterministically."
                is_novel = False
            else:
                prior_events = fetch_thread_events(tid)
                nov = check_article_novelty(
                    thread_title=str(nearest["title"]),
                    prior_events=prior_events,
                    article_title=str(art["title"]),
                    article_source=str(art["source"]),
                    article_date=date_str,
                    article_text=str(art.get("content") or art.get("summary_raw") or ""),
                    client=llm,
                )
                what_changed = nov.what_changed
                is_novel = nov.is_novel
            prev_centroid = parse_vec_literal(nearest.get("centroid_text"))
            prev_count = int(nearest.get("member_count") or 1)
            new_centroid = running_mean_vector(prev_centroid, prev_count, vec) if prev_centroid else vec
            attach_article_to_thread(
                thread_id=tid,
                article_id=aid,
                new_centroid=new_centroid,
                new_member_count=prev_count + 1,
                what_changed=what_changed,
                is_novel=is_novel,
            )
            art["thread_id"] = tid
            art["is_novel"] = is_novel
            art["source_count"] = int(nearest.get("source_count") or 1) + 1
            if is_novel:
                novel_candidates.append(art)
        else:
            tid = create_thread_with_article(
                article_id=aid,
                title=str(art["title"]),
                embedding=vec,
                source=str(art["source"]),
            )
            art["thread_id"] = tid
            art["is_novel"] = True
            art["source_count"] = 1
            novel_candidates.append(art)

    # 3. Deterministic pre-filter (0 LLM calls) -> 1 single compact ranking call
    novel_candidates = pre_filter_candidates(novel_candidates, primary_domains, limit=20)
    ranked_map: dict[str, tuple[int, str]] = {}
    if novel_candidates:
        ranked_out = rank_articles_batch(novel_candidates, client=llm)
        for r in ranked_out.items:
            ranked_map[r.article_id] = (r.relevance_score, r.category)

    for art in novel_candidates:
        score, cat = ranked_map.get(str(art["id"]), (5, "Models & Tools"))
        art["relevance_score"] = score
        art["category"] = cat

    top_items = sorted(novel_candidates, key=lambda a: int(a.get("relevance_score", 0)), reverse=True)[: settings.max_items]

    # 4. Batched claim/evidence extraction (1 call for ALL top items instead of 7-10!)
    artifacts_by_id: dict[str, list[dict[str, Any]]] = {}
    for art in top_items:
        aid = str(art["id"])
        arts = fetch_artifacts_for_article(aid)
        artifacts_by_id[aid] = arts
        art["artifacts"] = arts

    ev_map: dict[str, Any] = {}
    if top_items:
        ev_batch = extract_signal_evidence_batch(top_items, client=llm)
        ev_map = {e.article_id: e for e in ev_batch.items}

    enriched_items: list[dict[str, Any]] = []
    for art in top_items:
        aid = str(art["id"])
        tid = str(art["thread_id"])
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
    )
