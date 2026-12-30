"""Daily pipeline orchestration and GitHub Actions job summary writer."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from newsletter.config import get_settings, load_personas_config
from newsletter.deliver.smtp_sender import SMTPSender, send_to_subscribers
from newsletter.deliver.variants import build_all_persona_variants
from newsletter.evals.heal import heal_issue
from newsletter.evals.judge import judge_items_batch
from newsletter.evals.scorecard import build_scorecard_data, render_scorecard_html
from newsletter.llm.chains import edit_newsletter_issue, generate_role_lenses, write_newsletter_item
from newsletter.llm.client import LLMClient
from newsletter.llm.prompts import get_active_versions
from newsletter.llm.router import ModelRouter
from newsletter.render.render import render_daily_issue
from newsletter.render.site import write_issue_site_pages

logger = logging.getLogger(__name__)


def write_job_summary(summary_md: str) -> None:
    """Append run metrics to GITHUB_STEP_SUMMARY when running in GitHub Actions."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as fh:
            fh.write(summary_md + "\n")


def run_daily_pipeline(
    *,
    items: list[dict[str, Any]],
    subscribers: list[dict[str, str]] | None = None,
    dry_run: bool = True,
    issue_date: str | None = None,
    client: LLMClient | None = None,
) -> dict[str, Any]:
    """Execute write -> lenses -> edit -> eval/heal -> render -> site -> optional send."""
    settings = get_settings()
    date_str = issue_date or datetime.now(UTC).strftime("%Y-%m-%d")
    llm = client or LLMClient(settings=settings)
    router = ModelRouter.from_yaml(settings.config_dir)

    # 1. Write blurbs
    drafted: list[dict[str, Any]] = []
    for raw in items[: settings.max_items]:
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

    # 3. Editor copy
    editor_out = edit_newsletter_issue(date_str, drafted, client=llm)
    read_one = next((x for x in drafted if x["article_id"] == editor_out.read_one_article_id), drafted[0] if drafted else {})
    issue: dict[str, Any] = {
        "issue_date": date_str,
        "subject": editor_out.subject,
        "intro": editor_out.intro,
        "tldr": editor_out.tldr,
        "read_one_title": read_one.get("title", ""),
        "read_one_reason": editor_out.read_one_reason,
        "items": drafted,
    }

    # 4. Eval + auto-heal
    def _revise(it: dict[str, Any], _reason: str) -> dict[str, Any]:
        w = write_newsletter_item(it, client=llm)
        fixed = dict(it)
        fixed["blurb"] = w.blurb
        fixed["try_it"] = w.try_it
        return fixed

    outcome = heal_issue(
        issue,
        judge_fn=lambda batch: judge_items_batch(batch, client=llm, use_judge_2=bool(settings.groq_api_key)),
        revise_fn=_revise,
        min_items=settings.min_items,
        max_iterations=settings.heal_max_iterations,
    )
    issue["items"] = outcome.kept_items

    # 5. Render variants + scorecard + static site
    variants = build_all_persona_variants(issue)
    rendered_variants: dict[str, tuple[str, str, str]] = {}
    personas_meta = load_personas_config(settings.config_dir).get("personas", {})
    for key, var in variants.items():
        var["persona_label"] = str(personas_meta.get(key, {}).get("label", key.title()))
        html_out, text_out = render_daily_issue(var, inline_css=True)
        rendered_variants[key] = (str(var["subject"]), html_out, text_out)

    card = build_scorecard_data(
        issue_date=date_str,
        product_name=settings.product_name,
        stories_considered=len(items),
        outcome=outcome,
        models=router.active_model_map(),
        prompt_versions=get_active_versions(settings.prompts_dir),
    )
    scorecard_html = render_scorecard_html(card)
    write_issue_site_pages(
        settings.site_dir,
        product_name=settings.product_name,
        product_tagline=settings.product_tagline,
        issue_date=date_str,
        issue_html=rendered_variants["default"][1],
        scorecard_html=scorecard_html,
    )

    # 6. Deliver only if passed gate and SEND_ENABLED=true and not dry_run
    send_results: list[dict[str, str]] = []
    if outcome.status == "ready" and subscribers and not dry_run and settings.send_enabled:
        send_results = send_to_subscribers(
            sender=SMTPSender(settings),
            subscribers=subscribers,
            render_for_persona=rendered_variants,
            from_email=settings.from_email,
            daily_limit=settings.daily_send_limit,
            send_enabled=True,
            site_base_url=settings.site_base_url,
        )

    summary_md = (
        f"## {settings.product_name} Daily Run ({date_str})\n"
        f"- **Status:** `{outcome.status}`\n"
        f"- **Published items:** {len(outcome.kept_items)} | **Dropped:** {len(outcome.dropped_items)}\n"
        f"- **Overall score:** {outcome.overall_score}/5 | **Heal iterations:** {outcome.iterations_used}\n"
        f"- **LLM calls:** {llm.tracker.total_calls}/{llm.tracker.max_calls}\n"
    )
    write_job_summary(summary_md)
    return {
        "status": outcome.status,
        "issue_date": date_str,
        "overall_score": outcome.overall_score,
        "llm_calls": llm.tracker.total_calls,
        "send_results": send_results,
    }
