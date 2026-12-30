"""Render 'The Proof Receipt' email via Jinja2 -> MJML (official Node compiler) + plain text."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, select_autoescape

from newsletter.config import get_settings
from newsletter.render.compile import compile_mjml
from newsletter.render.sanitize import (
    assert_no_raw_artifacts,
    fit_preheader,
    safe_html_text,
    strip_markdown_plain,
    truncate_words,
)
from newsletter.render.theme import BrandTheme, load_brand_theme

TEMPLATES_DIR = Path(__file__).parent / "templates"


def _get_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2", "mjml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def estimate_reading_minutes(issue: dict[str, Any]) -> int:
    """Estimate reading time at ~200 words per minute (minimum 1 min)."""
    parts = [str(issue.get("intro", "")), str(issue.get("masthead_headline", ""))]
    parts.extend(str(b) for b in issue.get("tldr", []))
    for item in issue.get("items", []):
        parts.extend([str(item.get("title", "")), str(item.get("blurb", "")), str(item.get("lens_line", ""))])
    for hit in issue.get("quick_hits", []):
        parts.append(str(hit.get("title", "")))
    return max(1, round(len(" ".join(parts).split()) / 200))


def _format_issue_date(raw_date: str) -> str:
    try:
        return datetime.strptime(raw_date, "%Y-%m-%d").strftime("%d %b %Y").upper()
    except ValueError:
        return raw_date.upper()


def _receipt_label(url: str, fallback_idx: int) -> str:
    host = urlsplit(url).netloc.lower().removeprefix("www.")
    if "arxiv.org" in host:
        return "arXiv"
    if "github.com" in host:
        return "GitHub"
    if "huggingface.co" in host:
        return "Hugging Face"
    if "openai.com" in host:
        return "OpenAI"
    if "anthropic.com" in host:
        return "Anthropic"
    if "deepmind.google" in host:
        return "DeepMind"
    if "microsoft.com" in host:
        return "Microsoft"
    if "meta.com" in host:
        return "Meta AI"
    return host or f"Source {fallback_idx}"


def _prepare_story(
    raw: dict[str, Any],
    *,
    anchor: str,
    theme: BrandTheme,
    asset_base_url: str,
) -> dict[str, Any]:
    category = str(raw.get("category") or "Models & Tools")
    cat_style = theme.category_style(category)
    score = int(raw.get("signal_score", 0))
    sig_label = str(raw.get("signal_label") or "Single-source / rumor")
    sig_style = theme.signal_style(sig_label)

    receipt_urls = [str(u) for u in raw.get("receipt_urls", []) if u]
    receipts = [
        {"label": _receipt_label(u, i + 1), "url": u}
        for i, u in enumerate(receipt_urls)
    ]
    if raw.get("thread_id"):
        base = asset_base_url.rstrip("/")
        receipts.append({"label": "Thread timeline", "url": f"{base}/threads/{raw['thread_id']}.html"})

    has_verified = any(bool(a.get("verified")) for a in raw.get("artifacts", []))
    try_it_url: str | None = None
    if has_verified and receipt_urls or raw.get("try_it") and receipt_urls:
        try_it_url = receipt_urls[0]

    custom_banner = raw.get("illustration_url")
    banner_url = str(custom_banner) if custom_banner else f"{asset_base_url.rstrip('/')}/{cat_style.asset}"

    since = raw.get("update_since")
    update_tag = f"UPDATE · NEW SINCE {str(since).upper()}" if since else ""

    return {
        "article_id": str(raw.get("article_id", raw.get("id", anchor))),
        "anchor": anchor,
        "category": category,
        "cat_bg": cat_style.bg,
        "cat_fg": cat_style.fg,
        "banner_url": banner_url,
        "title": strip_markdown_plain(raw.get("title", "")),
        "url": str(raw.get("url", "#")),
        "signal_score": score,
        "signal_label": strip_markdown_plain(sig_label),
        "signal_cells": theme.signal_cells(score),
        "sig_fill": sig_style.fill,
        "sig_bg": sig_style.bg,
        "sig_fg": sig_style.fg,
        "blurb": truncate_words(raw.get("blurb", ""), max_words=75),
        "lens_line": strip_markdown_plain(raw.get("lens_line", "")),
        "receipts": receipts,
        "try_it_url": try_it_url,
        "update_tag": strip_markdown_plain(update_tag),
        "source": strip_markdown_plain(raw.get("source", "")),
    }


def _persona_plural(persona_label: str) -> str:
    low = persona_label.strip().lower()
    mapping = {
        "engineer": "engineers",
        "researcher": "researchers",
        "product / business": "product teams",
        "product": "product teams",
        "leader": "leaders",
        "student": "students",
    }
    return mapping.get(low, f"{low} readers")


def render_daily_issue(
    issue: dict[str, Any],
    *,
    inline_css: bool = True,  # kept for backward-compat signature; MJML always inlines
    unsubscribe_url: str | None = None,
    asset_base_url: str | None = None,
    theme: BrandTheme | None = None,
    weekly_chart_url: str | None = None,
    weekly_chart_alt: str = "",
) -> tuple[str, str]:
    """Render `(html, text)` for 'The Proof Receipt' newsletter using Jinja2 + Node MJML."""
    _ = inline_css
    settings = get_settings()
    t = theme or load_brand_theme(settings.config_dir)
    base_url = (asset_base_url or settings.site_base_url).rstrip("/")
    issue_date = str(issue.get("issue_date", "2026-12-30"))
    persona_label = strip_markdown_plain(issue.get("persona_label") or "Engineer")

    raw_items = list(issue.get("items", []))
    prepared = [
        _prepare_story(it, anchor=f"story-{i + 1}", theme=t, asset_base_url=base_url)
        for i, it in enumerate(raw_items)
    ]

    # Featured story = explicit read_one match, else first highest-signal item
    read_one_title = strip_markdown_plain(issue.get("read_one_title", ""))
    featured_idx = 0
    for idx, st in enumerate(prepared):
        if read_one_title and st["title"].lower() == read_one_title.lower():
            featured_idx = idx
            break
    featured = prepared[featured_idx] if prepared else None
    remaining = [st for idx, st in enumerate(prepared) if idx != featured_idx]

    # Group remaining full stories by category (preserving order)
    grouped_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for st in remaining:
        grouped_map[st["category"]].append(st)
    category_groups = [
        {
            "category": cat,
            "cat_fg": t.category_style(cat).fg,
            "stories": stories,
        }
        for cat, stories in grouped_map.items()
    ]

    # Today at a glance (3-5 rows)
    glance_items = [
        {
            "num": f"{i + 1:02d}",
            "title": st["title"],
            "anchor": st["anchor"],
            "signal_score": st["signal_score"],
            "sig_bg": st["sig_bg"],
            "sig_fg": st["sig_fg"],
        }
        for i, st in enumerate(prepared[:5])
    ]

    # By the numbers (3 pastel tiles)
    raw_stats = list(issue.get("stats", []))[:3]
    stat_tiles = [
        {
            "value": strip_markdown_plain(s.get("value", "")),
            "label": strip_markdown_plain(s.get("label", "")),
            "bg": t.stat_tiles[i % len(t.stat_tiles)]["bg"],
            "fg": t.stat_tiles[i % len(t.stat_tiles)]["fg"],
        }
        for i, s in enumerate(raw_stats)
    ]

    # Quick hits (2-column pairs)
    raw_hits = list(issue.get("quick_hits", []))
    hits = [
        {
            "category": str(h.get("category") or "Research"),
            "cat_fg": t.category_style(str(h.get("category") or "Research")).fg,
            "title": strip_markdown_plain(h.get("title", "")),
            "url": str(h.get("url", "#")),
            "signal_score": int(h.get("signal_score", 0)),
            "source": strip_markdown_plain(h.get("source", "Primary")),
        }
        for h in raw_hits
    ]
    quick_hit_rows = [hits[i : i + 2] for i in range(0, len(hits), 2)]

    # Promise ledger strip
    promise_items = []
    for p in issue.get("promises", []):
        ps = t.promise_style(str(p.get("status", "open")))
        promise_items.append(
            {
                "entity": strip_markdown_plain(p.get("entity", "")),
                "promise": strip_markdown_plain(p.get("promise", "")),
                "date_label": strip_markdown_plain(p.get("due_estimate") or p.get("made_at") or "TBD"),
                "pill_bg": ps.bg,
                "pill_fg": ps.fg,
                "pill_label": ps.label,
            }
        )

    # Counts for masthead subline & monospace receipt strip
    verified_count = sum(1 for st in prepared if "shipped" in st["signal_label"].lower() or "research" in st["signal_label"].lower())
    rumor_count = sum(1 for st in prepared if "rumor" in st["signal_label"].lower())
    self_reported_count = int(issue.get("self_reported_count", 0))
    dropped_count = int(issue.get("dropped_count", 0))
    reading_minutes = estimate_reading_minutes(issue)
    issue_num = int(issue.get("issue_number", 1))
    issue_number_padded = f"{issue_num:03d}"

    story_total = len(prepared) + len(hits)
    dropped_part = f" · {dropped_count} dropped for unsupported claims" if dropped_count else ""
    subline = f"{story_total} stories{dropped_part} · {reading_minutes} min read"
    meta_strip = (
        f"VERIFIED {verified_count} · SELF-REPORTED {self_reported_count} · "
        f"RUMOR {rumor_count} · {persona_label.upper()} EDITION"
    )

    subject = strip_markdown_plain(issue.get("subject", f"{t.name} Daily"))
    preheader_src = issue.get("preheader") or issue.get("intro") or subject
    preheader = fit_preheader(
        str(preheader_src),
        min_chars=int(t.layout.get("preheader_min_chars", 80)),
        max_chars=int(t.layout.get("preheader_max_chars", 120)),
    )
    masthead_headline = strip_markdown_plain(issue.get("masthead_headline") or subject)

    context = {
        "theme": t,
        "subject": safe_html_text(subject),
        "preheader": safe_html_text(preheader),
        "masthead_headline": masthead_headline,
        "issue_number_padded": issue_number_padded,
        "issue_date": issue_date,
        "issue_date_display": _format_issue_date(issue_date),
        "subline": subline,
        "meta_strip": meta_strip,
        "logo_url": f"{base_url}/{t.logo_png}",
        "persona_label": persona_label,
        "persona_plural": _persona_plural(persona_label),
        "glance_items": glance_items,
        "stat_tiles": stat_tiles,
        "featured": featured,
        "category_groups": category_groups,
        "quick_hit_rows": quick_hit_rows,
        "promise_items": promise_items,
        "weekly_chart_url": weekly_chart_url,
        "weekly_chart_alt": strip_markdown_plain(weekly_chart_alt),
        "scorecard_url": f"{base_url}/scorecards/{issue_date}.html",
        "preferences_url": f"{base_url}/preferences.html",
        "unsubscribe_url": unsubscribe_url or f"{base_url}/unsubscribe.html",
        "feedback_base_url": f"{base_url}/feedback.html?issue={issue_date}",
    }

    env = _get_env()
    mjml_source = env.get_template("daily.mjml.j2").render(**context)
    html_out = compile_mjml(mjml_source, minify=True, max_bytes=t.max_html_bytes)
    text_out = env.get_template("daily.txt.j2").render(**context)

    assert_no_raw_artifacts(text_out)
    assert_no_raw_artifacts(html_out)
    return html_out, text_out
