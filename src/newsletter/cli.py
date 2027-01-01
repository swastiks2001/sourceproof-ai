"""Typer CLI entry point for SourceProof AI."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx
import typer
from rich.console import Console
from rich.table import Table

from newsletter.config import (
    get_settings,
    load_personas_config,
    load_signal_config,
    load_sources_config,
    load_thresholds_config,
)
from newsletter.deliver.variants import build_persona_variant
from newsletter.enrich.artifacts import enrich_article_artifacts
from newsletter.enrich.github import fetch_recent_repo_releases, fetch_trending_ai_repos
from newsletter.enrich.huggingface import fetch_trending_models
from newsletter.ingest.arxiv import fetch_arxiv_categories
from newsletter.ingest.hackernews import fetch_hackernews
from newsletter.ingest.normalize import RawArticle
from newsletter.ingest.rss import fetch_rss_feed
from newsletter.llm.router import ModelRouter
from newsletter.rag.ask import ask_archive
from newsletter.render.render import render_daily_issue
from newsletter.store.db import get_connection, run_migrations
from newsletter.store.repositories import (
    fetch_recent_articles,
    record_github_star_snapshot,
    upsert_articles,
    upsert_artifact,
    upsert_source_health,
)

app = typer.Typer(help="SourceProof AI — evidence-first AI newsletter CLI.")
models_app = typer.Typer(help="Inspect and verify configured LLM model routing.")
threads_app = typer.Typer(help="Inspect tracked story threads and timelines.")
eval_app = typer.Typer(help="Run offline evals, judge calibration, and auto-heal demos.")
subs_app = typer.Typer(help="Manage newsletter subscribers in Supabase Postgres.")
promises_app = typer.Typer(help="Inspect the Promise Ledger.")
app.add_typer(models_app, name="models")
app.add_typer(threads_app, name="threads")
app.add_typer(eval_app, name="eval")
app.add_typer(subs_app, name="subscribers")
app.add_typer(promises_app, name="promises")

console = Console()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Prevent httpx from logging full URLs that may contain query-param API keys.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


@app.command("init-db")
def init_db() -> None:
    """Run pending SQL migrations against DATABASE_URL."""
    applied = run_migrations()
    if applied:
        console.print(f"[green]Applied migrations:[/green] {', '.join(applied)}")
    else:
        console.print("[yellow]Database is already up to date.[/yellow]")


@app.command("ingest")
def ingest(dry_run: bool = typer.Option(False, "--dry-run", help="Fetch without writing to DB.")) -> None:
    """Ingest articles from configured RSS feeds, arXiv, Hacker News, HF, and GitHub."""
    settings = get_settings()
    sources_cfg = load_sources_config(settings.config_dir)
    thresholds = load_thresholds_config(settings.config_dir)
    health_cfg = thresholds.get("source_health", {})
    degraded_after = int(health_cfg.get("degraded_after_failures", 3))
    disabled_after = int(health_cfg.get("disabled_after_failures", 7))

    collected: dict[str, RawArticle] = {}

    for feed in sources_cfg.get("feeds", []):
        if not feed.get("enabled", True):
            continue
        name = str(feed["name"])
        url = str(feed["url"])
        try:
            items = fetch_rss_feed(
                name,
                url,
                user_agent=settings.bot_user_agent,
                lookback_hours=settings.lookback_hours,
            )
            for item in items:
                collected.setdefault(item.url_hash, item)
            console.print(f"[green]OK[/green] {name}: {len(items)} items")
            if not dry_run and settings.database_url:
                upsert_source_health(
                    name, url, True, degraded_after=degraded_after, disabled_after=disabled_after
                )
        except Exception as exc:
            console.print(f"[red]FAIL[/red] {name}: {exc}")
            if not dry_run and settings.database_url:
                upsert_source_health(
                    name,
                    url,
                    False,
                    error=str(exc)[:500],
                    degraded_after=degraded_after,
                    disabled_after=disabled_after,
                )

    arxiv_cfg = sources_cfg.get("arxiv", {})
    if arxiv_cfg.get("enabled", False):
        try:
            items = fetch_arxiv_categories(
                arxiv_cfg.get("categories", []),
                max_results_per_category=int(arxiv_cfg.get("max_results_per_category", 15)),
                lookback_hours=settings.lookback_hours,
                user_agent=settings.bot_user_agent,
            )
            for item in items:
                collected.setdefault(item.url_hash, item)
            console.print(f"[green]OK[/green] arXiv: {len(items)} items")
        except Exception as exc:
            console.print(f"[red]FAIL[/red] arXiv: {exc}")

    hn_cfg = sources_cfg.get("hackernews", {})
    if hn_cfg.get("enabled", False):
        try:
            items = fetch_hackernews(
                api_url=str(hn_cfg.get("api_url")),
                queries=list(hn_cfg.get("queries", [])),
                min_points=int(hn_cfg.get("min_points", 100)),
                lookback_hours=settings.lookback_hours,
                max_results=int(hn_cfg.get("max_results", 30)),
                user_agent=settings.bot_user_agent,
            )
            for item in items:
                collected.setdefault(item.url_hash, item)
            console.print(f"[green]OK[/green] Hacker News: {len(items)} items")
        except Exception as exc:
            console.print(f"[red]FAIL[/red] Hacker News: {exc}")

    hf_cfg = sources_cfg.get("huggingface_trending", {})
    if hf_cfg.get("enabled", False):
        try:
            items = fetch_trending_models(
                limit=int(hf_cfg.get("limit", 15)),
                user_agent=settings.bot_user_agent,
            )
            for item in items:
                collected.setdefault(item.url_hash, item)
            console.print(f"[green]OK[/green] Hugging Face Trending: {len(items)} items")
        except Exception as exc:
            console.print(f"[red]FAIL[/red] Hugging Face Trending: {exc}")

    gh_cfg = sources_cfg.get("github_trending", {})
    if gh_cfg.get("enabled", False):
        notable = list(gh_cfg.get("notable_repos", []))
        if notable:
            try:
                rel_items = fetch_recent_repo_releases(
                    notable,
                    lookback_hours=max(settings.lookback_hours, 72),
                    user_agent=settings.bot_user_agent,
                    token=settings.github_token,
                )
                for item in rel_items:
                    collected.setdefault(item.url_hash, item)
                console.print(f"[green]OK[/green] GitHub Releases: {len(rel_items)} items")
            except Exception as exc:
                console.print(f"[red]FAIL[/red] GitHub Releases: {exc}")
        try:
            snap_fn = (
                (lambda repo_name, stars: record_github_star_snapshot(repo_name, stars))
                if (not dry_run and settings.database_url)
                else None
            )
            items = fetch_trending_ai_repos(
                list(gh_cfg.get("topics", [])),
                min_stars=int(gh_cfg.get("min_stars", 100)),
                min_star_delta=int(gh_cfg.get("min_star_delta", 5)),
                limit=int(gh_cfg.get("limit", 15)),
                user_agent=settings.bot_user_agent,
                token=settings.github_token,
                snapshot_delta_fn=snap_fn,
            )
            for item in items:
                collected.setdefault(item.url_hash, item)
            console.print(f"[green]OK[/green] GitHub Trending: {len(items)} items")
        except Exception as exc:
            console.print(f"[red]FAIL[/red] GitHub Trending: {exc}")

    all_items = list(collected.values())
    console.print(f"\nTotal unique articles collected: [bold]{len(all_items)}[/bold]")
    if not dry_run and settings.database_url:
        count = upsert_articles(all_items)
        console.print(f"[green]Upserted {count} articles into Postgres.[/green]")
    elif dry_run:
        console.print("[yellow]Dry run: skipped database upsert.[/yellow]")


@app.command("enrich")
def enrich(limit: int = typer.Option(30, "--limit", help="Max recent articles to enrich.")) -> None:
    """Discover and verify primary sources and artifacts for recent articles."""
    settings = get_settings()
    signal_cfg = load_signal_config(settings.config_dir)
    primary_domains = list(signal_cfg.get("primary_domains", []))
    rows = fetch_recent_articles(limit=limit)
    enriched_count = 0

    for row in rows:
        artifacts = enrich_article_artifacts(
            row["url"],
            [],
            primary_domains,
            user_agent=settings.bot_user_agent,
            github_token=settings.github_token,
        )
        for art in artifacts:
            d24: int | None = None
            d7: int | None = None
            if art.kind == "repo" and art.github_stars is not None and settings.database_url:
                from newsletter.enrich.primary_sources import parse_github_repo

                parsed = parse_github_repo(art.url)
                if parsed:
                    d24, d7 = record_github_star_snapshot(f"{parsed[0]}/{parsed[1]}", art.github_stars)
            upsert_artifact(
                article_id=str(row["id"]),
                thread_id=str(row["thread_id"]) if row.get("thread_id") else None,
                kind=art.kind,
                url=art.url,
                verified=art.verified,
                github_stars=art.github_stars,
                hf_downloads=art.hf_downloads,
                hf_likes=art.hf_likes,
                license_spdx=art.license_spdx,
                language=art.language,
                latest_release_tag=art.latest_release_tag,
                latest_release_at=art.latest_release_at,
                stars_delta_24h=d24,
                stars_delta_7d=d7,
            )
            enriched_count += 1

    console.print(f"[green]Enriched {enriched_count} artifacts across {len(rows)} articles.[/green]")


@models_app.command("check")
def models_check() -> None:
    """Show configured role routing and verify model IDs against live provider APIs."""
    settings = get_settings()
    router = ModelRouter.from_yaml(settings.config_dir)

    table = Table(title=f"{settings.product_name} — Model Routing Check")
    table.add_column("Role", style="cyan")
    table.add_column("Provider")
    table.add_column("Model")
    table.add_column("Fallback")
    table.add_column("Status")

    live_google_models: set[str] | None = None
    if settings.google_api_key:
        try:
            resp = httpx.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": settings.google_api_key},
                timeout=15.0,
            )
            resp.raise_for_status()
            live_google_models = {
                str(m["name"]).removeprefix("models/") for m in resp.json().get("models", [])
            }
        except Exception as exc:
            console.print(f"[yellow]Warning: could not query Google AI Studio models: {exc}[/yellow]")

    for role_name, cfg in router.roles.items():
        if not cfg.enabled or not cfg.model:
            status = "[dim]disabled[/dim]"
        elif cfg.provider == "google":
            if live_google_models is None:
                status = "[yellow]key unset[/yellow]"
            elif cfg.model in live_google_models:
                status = "[green]available[/green]"
            else:
                status = "[red]not found on key[/red]"
        elif cfg.provider == "groq":
            status = "[green]key set[/green]" if settings.groq_api_key else "[yellow]optional (key unset)[/yellow]"
        else:
            status = "[yellow]unverified[/yellow]"

        table.add_row(role_name, cfg.provider, cfg.model or "-", cfg.fallback_role or "-", status)

    console.print(table)


@app.command("build")
def build(
    dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run", help="Render preview to out/preview.html."),
    persona: str = typer.Option("engineer", "--persona", help="Reader role lens for the preview."),
) -> None:
    """Build a newsletter issue and render `out/preview.html` + `out/preview.txt`."""
    settings = get_settings()
    personas_cfg = load_personas_config(settings.config_dir).get("personas", {})
    persona_label = str(personas_cfg.get(persona, {}).get("label", persona.title()))
    issue_date = datetime.now(UTC).strftime("%Y-%m-%d")

    sample_issue = {
        "issue_date": issue_date,
        "subject": "Open weights release, sparse attention paper & policy update",
        "intro": (
            f"Today's {settings.product_name} cuts through the noise with one verified "
            "open-weights release, one reproducible arXiv paper, and one policy update."
        ),
        "tldr": [
            "An open-weights model shipped with Apache-2.0 repo, eval scripts, and HF weights.",
            "A new sparse attention paper cuts 64k-token memory overhead with published benchmarks.",
            "Regulatory guidance clarified reporting timelines for frontier deployments.",
        ],
        "read_one_title": "Open-Weights Release with Reproducible Evals",
        "read_one_reason": "It ships verifiable weights, eval scripts, and an Apache-2.0 repository you can run today.",
        "items": [
            {
                "article_id": "preview-1",
                "thread_id": "thread-demo-1",
                "title": "Open-Weights Release with Reproducible Evals",
                "url": "https://github.com/vllm-project/vllm",
                "category": "Open Source",
                "signal_score": 88,
                "signal_label": "Shipped & verifiable",
                "blurb": (
                    "The release includes downloadable weights, Docker images, and evaluation scripts "
                    "under Apache-2.0. Independent checks match the published latency range on single-GPU setups."
                ),
                "lenses": {
                    "engineer": "Drop-in OpenAI-compatible serving lowers self-hosting integration risk.",
                    "researcher": "Published training config and ablations enable direct replication.",
                    "product": "Permissive licensing reduces vendor lock-in for commercial launches.",
                    "leader": "Lowers inference cost variance and simplifies security review.",
                    "student": "Clean codebase to trace modern inference serving end to end.",
                },
                "receipt_urls": ["https://github.com/vllm-project/vllm"],
                "try_it": "Try it in 5 minutes: clone the repo and run the quickstart server.",
            },
            {
                "article_id": "preview-2",
                "thread_id": "thread-demo-2",
                "title": "Sparse Attention Cuts Long-Context Memory Overhead",
                "url": "https://arxiv.org/abs/2501.00001",
                "category": "Research",
                "signal_score": 76,
                "signal_label": "Research result",
                "blurb": (
                    "Researchers published a sparse attention kernel benchmarked on 64k-token contexts, "
                    "reporting lower peak VRAM usage while keeping perplexity within 0.2 of dense attention."
                ),
                "lenses": {
                    "engineer": "Track kernel packaging before moving off dense FlashAttention.",
                    "researcher": "Strong baseline for long-context efficiency ablations.",
                    "product": "Could lower long-document processing costs once broadly supported.",
                    "leader": "Signals continued hardware efficiency gains beyond raw model size.",
                    "student": "Clear visual breakdown of why KV cache dominates inference cost.",
                },
                "receipt_urls": ["https://arxiv.org/abs/2501.00001"],
                "try_it": None,
            },
        ],
    }

    variant = build_persona_variant(sample_issue, persona, persona_label=persona_label)
    html, text = render_daily_issue(variant, inline_css=True)
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    html_path = settings.out_dir / "preview.html"
    txt_path = settings.out_dir / "preview.txt"
    html_path.write_text(html, encoding="utf-8")
    txt_path.write_text(text, encoding="utf-8")

    console.print(f"[green]Rendered preview:[/green] {html_path}")
    console.print(f"[green]Plain-text alt:[/green] {txt_path}")
    if not dry_run:
        console.print("[yellow]Full DB/eval-gated pipeline runs in Phase 3/4.[/yellow]")


@app.command("ask")
def ask(question: str, k: int = typer.Option(5, "--k", help="Number of archive excerpts to retrieve.")) -> None:
    """Ask a cited question over the indexed newsletter archive."""
    res = ask_archive(question, k=k)
    console.print(f"\n[bold]Answer:[/bold] {res.answer}\n")
    if res.sources:
        console.print("[bold]Sources:[/bold]")
        for src in res.sources:
            console.print(f"- {src['source']}: {src['url']}")


@threads_app.command("list")
def threads_list(limit: int = typer.Option(20, "--limit")) -> None:
    """List recent story threads from Postgres."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, source_count, signal_score, signal_label, status, last_update_at
            FROM threads
            ORDER BY last_update_at DESC
            LIMIT %s
            """,
            (limit,),
        )
        rows = cur.fetchall()

    if not rows:
        console.print("[yellow]No story threads recorded yet.[/yellow]")
        return

    table = Table(title="Story Threads")
    table.add_column("ID")
    table.add_column("Title")
    table.add_column("Sources")
    table.add_column("Signal")
    table.add_column("Status")
    for row in rows:
        table.add_row(
            str(row["id"])[:8],
            str(row["title"]),
            str(row["source_count"]),
            f"{row['signal_score']} ({row['signal_label']})",
            str(row["status"]),
        )
    console.print(table)


@threads_app.command("show")
def threads_show(thread_id: str) -> None:
    """Show timeline events for a specific story thread."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, title, summary, signal_score, signal_label FROM threads WHERE id = %s", (thread_id,))
        thread = cur.fetchone()
        if not thread:
            console.print(f"[red]Thread not found:[/red] {thread_id}")
            raise typer.Exit(code=1)
        cur.execute(
            """
            SELECT event_date, what_changed, is_novel
            FROM thread_events
            WHERE thread_id = %s
            ORDER BY event_date ASC
            """,
            (thread_id,),
        )
        events = cur.fetchall()

    console.print(f"[bold]{thread['title']}[/bold] — Signal {thread['signal_score']}/100 ({thread['signal_label']})")
    for ev in events:
        tag = "NOVEL" if ev["is_novel"] else "repeat"
        console.print(f"- [{ev['event_date']}] ({tag}) {ev['what_changed']}")


@eval_app.command("calibrate")
def eval_calibrate(
    dataset: str = typer.Option("evals/datasets/human_labels.jsonl", "--dataset"),
    live: bool = typer.Option(False, "--live", help="Re-run the active judge role against the dataset."),
) -> None:
    """Measure judge agreement (exact, within-1, Spearman, Cohen's kappa) vs human labels."""
    from pathlib import Path

    from newsletter.evals.calibration import compute_calibration, load_human_labels
    from newsletter.evals.judge import judge_items_batch
    from newsletter.llm.client import LLMClient

    rows = load_human_labels(Path(dataset))
    if not rows:
        console.print(f"[red]No labels found at {dataset}[/red]")
        raise typer.Exit(code=1)

    human = [float(r["human_faithfulness"]) for r in rows]
    if live:
        llm = LLMClient()
        scores = judge_items_batch(rows, client=llm)
        score_map = {s.article_id: float(s.faithfulness) for s in scores}
        judge = [score_map.get(str(r.get("article_id", "")), 1.0) for r in rows]
    else:
        judge = [float(r["judge_faithfulness"]) for r in rows]

    rep = compute_calibration(human, judge)
    status = (
        "[green]TRUSTED[/green]"
        if rep.trusted
        else "[red]UNTRUSTED (requires >=40 items, within-1>=80%, kappa>=0.40)[/red]"
    )
    console.print(
        f"Calibration ({rep.count} items, live={live}): exact={rep.exact_match:.2%}, "
        f"within_1={rep.within_1:.2%}, spearman={rep.spearman:.3f}, "
        f"kappa={rep.cohens_kappa:.3f} -> {status}"
    )
    if not rep.trusted:
        raise typer.Exit(code=1)


@eval_app.command("export-for-labeling")
def eval_export_for_labeling(
    last: int = typer.Option(50, "--last", help="Number of recent published items to export."),
    out: str = typer.Option("out/labeling.csv", "--out", help="Destination CSV path."),
) -> None:
    """Export real blurbs + source text from Postgres as CSV for human scoring."""
    import csv
    from pathlib import Path

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT ni.article_id::text, a.title, a.source, a.url, ni.blurb,
                   COALESCE(NULLIF(a.content, ''), a.summary_raw, '') AS source_text,
                   COALESCE(t.signal_score, 0) AS signal_score,
                   COALESCE(t.signal_label, '') AS signal_label
            FROM newsletter_items ni
            LEFT JOIN articles a ON a.id = ni.article_id
            LEFT JOIN threads t ON t.id = ni.thread_id
            ORDER BY ni.id DESC
            LIMIT %s
            """,
            (last,),
        )
        rows = list(cur.fetchall())

    dest = Path(out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "article_id",
        "title",
        "source",
        "url",
        "blurb",
        "source_text",
        "signal_score",
        "signal_label",
        "human_faithfulness",
        "human_signal_honesty",
        "human_newsworthiness",
        "judge_faithfulness",
        "notes",
    ]
    with dest.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(
                {
                    "article_id": r["article_id"] or "",
                    "title": r["title"] or "",
                    "source": r["source"] or "",
                    "url": r["url"] or "",
                    "blurb": r["blurb"] or "",
                    "source_text": str(r["source_text"] or "")[:2500],
                    "signal_score": r["signal_score"],
                    "signal_label": r["signal_label"] or "",
                    "human_faithfulness": "",
                    "human_signal_honesty": "",
                    "human_newsworthiness": "",
                    "judge_faithfulness": "",
                    "notes": "",
                }
            )
    console.print(f"[green]Exported {len(rows)} real items for labeling:[/green] {dest}")


@eval_app.command("import-labels")
def eval_import_labels(
    csv_path: str = typer.Argument(..., help="Completed CSV with human_faithfulness scores (1-5)."),
    dest: str = typer.Option("evals/datasets/human_labels.jsonl", "--dest"),
) -> None:
    """Import completed human-label CSV rows into `evals/datasets/human_labels.jsonl`."""
    import csv
    import json
    from pathlib import Path

    src = Path(csv_path)
    if not src.exists():
        console.print(f"[red]CSV not found:[/red] {src}")
        raise typer.Exit(code=1)

    imported: list[dict[str, object]] = []
    with src.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            hf = (row.get("human_faithfulness") or "").strip()
            if not hf:
                continue
            item: dict[str, object] = {
                "article_id": (row.get("article_id") or "").strip(),
                "title": (row.get("title") or "").strip(),
                "blurb": (row.get("blurb") or "").strip(),
                "source_text": (row.get("source_text") or "").strip(),
                "signal_score": int(row["signal_score"]) if (row.get("signal_score") or "").isdigit() else 0,
                "signal_label": (row.get("signal_label") or "").strip(),
                "human_faithfulness": float(hf),
                "judge_faithfulness": float(row["judge_faithfulness"]) if (row.get("judge_faithfulness") or "").strip() else float(hf),
                "notes": (row.get("notes") or "").strip(),
            }
            if (row.get("human_signal_honesty") or "").strip():
                item["human_signal_honesty"] = float(row["human_signal_honesty"])
            if (row.get("human_newsworthiness") or "").strip():
                item["human_newsworthiness"] = float(row["human_newsworthiness"])
            imported.append(item)

    if not imported:
        console.print("[red]No scored rows found (fill human_faithfulness 1-5).[/red]")
        raise typer.Exit(code=1)

    out_path = Path(dest)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for rec in imported:
            fh.write(json.dumps(rec) + "\n")
    console.print(f"[green]Imported {len(imported)} real labeled items into[/green] {out_path}")


@eval_app.command("run")
def eval_run(
    dataset: str = typer.Option("evals/datasets/golden.jsonl", "--dataset"),
    report_out: str = typer.Option("evals/reports/latest.md", "--report-out"),
) -> None:
    """Run offline LLM-as-a-judge evaluation over a golden JSONL dataset."""
    from pathlib import Path

    from newsletter.evals.report import format_eval_report_md
    from newsletter.evals.runner import run_offline_eval

    metrics = run_offline_eval(Path(dataset))
    md = format_eval_report_md(metrics, title=f"Offline Eval — {dataset}")
    out_path = Path(report_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"[green]Saved report:[/green] {out_path}")


@eval_app.command("demo-heal")
def eval_demo_heal() -> None:
    """Offline dry-run demo showing an item failing Gate 1/2, getting revised, and passing."""
    from newsletter.evals.heal import heal_issue
    from newsletter.evals.scorecard import build_scorecard_data, render_scorecard_html
    from newsletter.llm.prompts import get_active_versions
    from newsletter.llm.schemas import JudgeItemScore

    cats = ["Open Source", "Research", "Models & Tools", "Industry & Funding", "Policy & Safety"]
    items = [
        {
            "article_id": str(i),
            "title": f"Verified Story {i}",
            "url": "https://github.com/vllm-project/vllm",
            "category": cats[i],
            "signal_score": 84,
            "signal_label": "Shipped & verifiable",
            "blurb": (
                "The team shipped open weights and evaluation scripts under Apache-2.0 with public documentation. "
                "Independent checks confirmed consistent outputs across standard benchmark suites and reproducible "
                "deployment instructions ready for immediate engineering evaluation."
            ),
            "source_text": "Open weights and evaluation scripts shipped under Apache-2.0.",
            "receipt_urls": ["https://github.com/vllm-project/vllm"],
            "artifacts": [{"kind": "repo", "verified": True, "url": "https://github.com/vllm-project/vllm"}],
            "lenses": {"engineer": "Straightforward self-hosting via Apache-2.0 repo."},
        }
        for i in range(5)
    ]
    # Inject a deliberate flaw into item 0 (hype word + ungrounded number)
    items[0]["blurb"] += " This revolutionary update is 99% faster."
    seen = {"revised": False}

    def demo_judge(batch: list[dict]) -> list[JudgeItemScore]:
        scores: list[JudgeItemScore] = []
        for it in batch:
            bad = it["article_id"] == "0" and not seen["revised"]
            scores.append(
                JudgeItemScore(
                    article_id=it["article_id"],
                    faithfulness_reasoning="Ungrounded 99% claim." if bad else "Fully grounded in source.",
                    faithfulness=2 if bad else 5,
                    signal_honesty_reasoning="Hype language overstated." if bad else "Matches verified repo.",
                    signal_honesty=3 if bad else 5,
                    relevance=4,
                    clarity=4,
                    insight=4,
                    context_use=4,
                    lens_quality=4,
                    failure_tags=["hallucination", "overstated_signal"] if bad else [],  # type: ignore[arg-type]
                )
            )
        return scores

    def demo_revise(it: dict, _reason: str) -> dict:
        seen["revised"] = True
        fixed = dict(it)
        fixed["blurb"] = it["blurb"].replace(" This revolutionary update is 99% faster.", "")
        return fixed

    outcome = heal_issue(
        {"subject": "Verified AI news digest", "intro": "Calm summary.", "items": items},
        judge_fn=demo_judge,
        revise_fn=demo_revise,
        min_items=5,
        max_iterations=2,
    )
    settings = get_settings()
    router = ModelRouter.from_yaml(settings.config_dir)
    card = build_scorecard_data(
        issue_date=datetime.now(UTC).strftime("%Y-%m-%d"),
        product_name=settings.product_name,
        stories_considered=14,
        outcome=outcome,
        models=router.active_model_map(),
        prompt_versions=get_active_versions(settings.prompts_dir),
    )
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    sc_path = settings.out_dir / "scorecard-demo.html"
    sc_path.write_text(render_scorecard_html(card), encoding="utf-8")

    console.print(f"Heal status: [bold green]{outcome.status}[/bold green] | iterations={outcome.iterations_used} | overall={outcome.overall_score}/5")
    for act in outcome.actions:
        console.print(f"  - iter {act.iteration} [{act.action}] item={act.article_id}: {act.reason}")
    console.print(f"[green]Demo scorecard written:[/green] {sc_path}")


@subs_app.command("add")
def subscribers_add(
    email: str,
    persona: str = typer.Option("engineer", "--persona"),
    stack: str = typer.Option("", "--stack", help="Comma-separated stack tags."),
) -> None:
    """Add or reactivate a subscriber directly in Postgres."""
    tags = [t.strip() for t in stack.split(",") if t.strip()]
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO subscribers (email, status, persona, stack_tags, confirmed_at)
            VALUES (%s, 'active', %s, %s, NOW())
            ON CONFLICT (email) DO UPDATE SET
                status = 'active',
                persona = EXCLUDED.persona,
                stack_tags = EXCLUDED.stack_tags
            """,
            (email, persona, tags),
        )
        conn.commit()
    console.print(f"[green]Subscriber active:[/green] {email} (persona={persona}, stack={tags})")


@subs_app.command("list")
def subscribers_list() -> None:
    """List subscribers from Postgres."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT email, status, persona, stack_tags FROM subscribers ORDER BY created_at DESC")
        rows = cur.fetchall()
    if not rows:
        console.print("[yellow]No subscribers yet.[/yellow]")
        return
    table = Table(title="Subscribers")
    table.add_column("Email")
    table.add_column("Status")
    table.add_column("Persona")
    table.add_column("Stack Tags")
    for r in rows:
        table.add_row(str(r["email"]), str(r["status"]), str(r["persona"]), ", ".join(r["stack_tags"] or []))
    console.print(table)


@subs_app.command("remove")
def subscribers_remove(email: str) -> None:
    """Unsubscribe an email address."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("UPDATE subscribers SET status = 'unsubscribed' WHERE email = %s", (email,))
        conn.commit()
    console.print(f"[yellow]Unsubscribed:[/yellow] {email}")


@app.command("render-issue")
def render_issue_cmd(
    date: str = typer.Option(..., "--date", help="Issue date YYYY-MM-DD in site/src/content/issues/."),
    persona: str = typer.Option("engineer", "--persona", help="Reader role lens."),
    asset_base_url: str = typer.Option("", "--asset-base-url", help="Override public site/asset base URL."),
    send_preview: bool = typer.Option(False, "--send-preview", help="Send ONE preview email to OWNER_EMAIL only."),
) -> None:
    """Re-render a stored issue JSON to out/issue-<date>.html + .txt with ZERO LLM calls."""
    from newsletter.deliver.base import EmailPayload
    from newsletter.deliver.smtp_sender import SMTPSender
    from newsletter.render.site import load_issue_for_render

    settings = get_settings()
    personas_cfg = load_personas_config(settings.config_dir).get("personas", {})
    persona_label = str(personas_cfg.get(persona, {}).get("label", persona.title()))
    raw_issue = load_issue_for_render(settings.site_dir, date)
    variant = build_persona_variant(raw_issue, persona, persona_label=persona_label)
    base_url = asset_base_url.strip() or settings.site_base_url
    html_out, txt_out = render_daily_issue(variant, inline_css=True, asset_base_url=base_url)

    settings.out_dir.mkdir(parents=True, exist_ok=True)
    html_path = settings.out_dir / f"issue-{date}.html"
    txt_path = settings.out_dir / f"issue-{date}.txt"
    html_path.write_text(html_out, encoding="utf-8")
    txt_path.write_text(txt_out, encoding="utf-8")
    console.print(f"[green]Rendered from stored JSON (0 LLM calls):[/green] {html_path} ({len(html_out.encode('utf-8'))} bytes)")
    console.print(f"[green]Plain-text alt:[/green] {txt_path}")

    if send_preview:
        if not settings.owner_email or not settings.smtp_user or not settings.smtp_password:
            console.print("[red]OWNER_EMAIL, SMTP_USER, and SMTP_PASSWORD must be set for --send-preview.[/red]")
            raise typer.Exit(code=1)
        base = settings.site_base_url.rstrip("/")
        # Replace placeholders with non-subscriber preview URLs (owner preview only).
        preview_html = (
            html_out.replace("{{MANAGE_URL}}", f"{base}/preferences/")
            .replace("{{UNSUB_URL}}", f"{base}/unsubscribe/")
            .replace("{{FEEDBACK_URL}}", f"{base}/feedback/?issue={date}")
        )
        preview_txt = (
            txt_out.replace("{{MANAGE_URL}}", f"{base}/preferences/")
            .replace("{{UNSUB_URL}}", f"{base}/unsubscribe/")
            .replace("{{FEEDBACK_URL}}", f"{base}/feedback/?issue={date}")
        )
        with SMTPSender(settings, throttle_seconds=0.0) as sender:
            sender.send(
                EmailPayload(
                    to_email=settings.owner_email,
                    subject=f"[Preview] {variant['subject']}",
                    html_body=preview_html,
                    text_body=preview_txt,
                    from_email=f"{settings.product_name} <{settings.from_email or settings.smtp_user}>",
                )
            )
        console.print(f"[green]Preview email sent ONLY to OWNER_EMAIL:[/green] {settings.owner_email}")


@app.command("run-daily")
def run_daily_cmd(
    dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run", help="Run full DB pipeline without sending email."),
    limit: int = typer.Option(40, "--limit", help="Max recent articles to process."),
) -> None:
    """Run the real end-to-end daily issue pipeline from Postgres."""
    from newsletter.pipeline import run_daily_from_db

    res = run_daily_from_db(dry_run=dry_run, limit=limit)
    console.print(
        f"[green]run-daily complete:[/green] status={res['status']} "
        f"overall={res['overall_score']} llm_calls={res['llm_calls']} "
        f"newsletter_id={res['newsletter_id']}"
    )


@app.command("weekly")
def weekly_cmd(dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run")) -> None:
    """Render the Sunday weekly edition using REAL hindsight, promises, and top threads from Postgres."""
    from newsletter.memory.hindsight import compare_loudest_vs_adopted
    from newsletter.store.repositories import fetch_weekly_intelligence
    from newsletter.weekly import render_weekly_edition

    settings = get_settings()
    data = fetch_weekly_intelligence()
    grouped: dict[str, list[dict]] = {"kept": [], "overdue": [], "open": [], "broken": []}
    for p in data["promises"]:
        grouped.setdefault(str(p.get("status", "open")), []).append(p)

    html, text = render_weekly_edition(
        loudest_vs_adopted=compare_loudest_vs_adopted(data["hindsight"]),
        promise_summary=grouped,
        top_threads=data["top_threads"],
    )
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    html_path = settings.out_dir / "weekly-preview.html"
    txt_path = settings.out_dir / "weekly-preview.txt"
    html_path.write_text(html, encoding="utf-8")
    txt_path.write_text(text, encoding="utf-8")
    console.print(
        f"[green]Weekly edition rendered from DB:[/green] {html_path} "
        f"(hindsight={len(data['hindsight'])}, promises={len(data['promises'])}, threads={len(data['top_threads'])})"
    )


@promises_app.command("list")
def promises_list(status: str = typer.Option("", "--status", help="Filter: open|kept|overdue|broken")) -> None:
    """List promises from the Promise Ledger."""
    with get_connection() as conn, conn.cursor() as cur:
        if status:
            cur.execute("SELECT entity, promise, due_estimate, status FROM promises WHERE status = %s ORDER BY made_at DESC", (status,))
        else:
            cur.execute("SELECT entity, promise, due_estimate, status FROM promises ORDER BY made_at DESC")
        rows = cur.fetchall()
    if not rows:
        console.print("[yellow]No promises recorded yet.[/yellow]")
        return
    table = Table(title="Promise Ledger")
    table.add_column("Entity")
    table.add_column("Promise")
    table.add_column("Due")
    table.add_column("Status")
    for r in rows:
        table.add_row(str(r["entity"]), str(r["promise"]), str(r["due_estimate"] or "-"), str(r["status"]))
    console.print(table)


@app.command("improve")
def improve_cmd(
    dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run"),
    repo: str = typer.Option("swastiks2001/sourceproof-ai", "--repo"),
) -> None:
    """Run the weekly self-improvement analyzer over REAL 4-week DB history and optionally open a PR."""
    from newsletter.agents.improver.analyze import analyze_history
    from newsletter.agents.improver.pull_request import open_improvement_pr
    from newsletter.store.repositories import fetch_improver_history

    settings = get_settings()
    history = fetch_improver_history(days=28)
    diag = analyze_history(
        eval_items=history["eval_items"],
        source_health=history["source_health"],
        hindsight_pairs=history["hindsight_pairs"],
        reader_feedback=history["reader_feedback"],
    )
    console.print(f"[green]Improver analysis complete (dry_run={dry_run}):[/green] {diag}")
    if not dry_run and diag["top_failure_tags"] and settings.github_token:
        top_tag, count = diag["top_failure_tags"][0]
        pr = open_improvement_pr(
            repo_full_name=repo,
            head_branch=f"improver/{top_tag}",
            title=f"improver: address recurring {top_tag} ({count} hits in 28d)",
            body=f"Automated diagnosis (never auto-merged):\n\n```json\n{diag}\n```",
            github_token=settings.github_token,
        )
        console.print(f"[green]Opened PR:[/green] {pr.get('html_url')}")
