"""Render 'The Proof Receipt' email via Jinja2 -> MJML (official Node compiler) + plain text."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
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


def _receipt_label(url: str, fallback_idx: int = 1) -> str:
    """Map primary-source URLs to readable outlet labels; never emit generic 'Source'."""
    host = urlsplit(url).netloc.lower().removeprefix("www.")
    mapping = (
        ("arxiv.org", "arXiv"),
        ("github.com", "GitHub"),
        ("huggingface.co", "Hugging Face"),
        ("openai.com", "OpenAI"),
        ("anthropic.com", "Anthropic"),
        ("deepmind.google", "DeepMind"),
        ("blog.google", "Google AI"),
        ("research.google", "Google Research"),
        ("ai.google.dev", "Google AI Dev"),
        ("ai.meta.com", "Meta AI"),
        ("mistral.ai", "Mistral"),
        ("nvidia.com", "NVIDIA"),
        ("microsoft.com", "Microsoft"),
        ("pytorch.org", "PyTorch"),
        ("vllm.ai", "vLLM"),
        ("paperswithcode.com", "Papers with Code"),
        ("zenodo.org", "Zenodo"),
        ("techcrunch.com", "TechCrunch"),
        ("theverge.com", "The Verge"),
        ("technologyreview.com", "MIT Tech Review"),
        ("venturebeat.com", "VentureBeat"),
        ("news.ycombinator.com", "Hacker News"),
    )
    for domain, label in mapping:
        if host == domain or host.endswith(f".{domain}"):
            return label
    return host or f"link-{fallback_idx}"


def _format_stars(n: int) -> str:
    if n >= 1000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return str(n)


def _format_relative_date(raw_iso: str | None) -> str:
    if not raw_iso:
        return ""
    try:
        dt = datetime.fromisoformat(str(raw_iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        days = max(0, (datetime.now(UTC) - dt).days)
        if days == 0:
            return "today"
        if days == 1:
            return "1 day ago"
        if days < 30:
            return f"{days} days ago"
        return dt.strftime("%d %b %Y")
    except ValueError:
        return ""


def format_repo_receipt_line(repo_meta: dict[str, Any] | None) -> str:
    """Format monospace repo receipt strictly from verified GitHub API fields, hiding missing ones."""
    if not repo_meta:
        return ""
    parts: list[str] = ["GITHUB"]
    full_name = str(repo_meta.get("full_name") or "").strip()
    if full_name:
        parts.append(full_name)
    stars = repo_meta.get("stars")
    if isinstance(stars, int) and stars > 0:
        d7 = repo_meta.get("stars_delta_7d")
        d24 = repo_meta.get("stars_delta_24h")
        if isinstance(d7, int) and d7 > 0:
            parts.append(f"★ {_format_stars(stars)} (+{d7} this week)")
        elif isinstance(d24, int) and d24 > 0:
            parts.append(f"★ {_format_stars(stars)} (+{d24} today)")
        else:
            parts.append(f"★ {_format_stars(stars)}")
    lic = str(repo_meta.get("license") or "").strip()
    if lic:
        parts.append(lic)
    lang = str(repo_meta.get("language") or "").strip()
    if lang:
        parts.append(lang)
    rel_tag = str(repo_meta.get("latest_release_tag") or "").strip()
    rel_when = _format_relative_date(repo_meta.get("latest_release_at"))
    if rel_tag and rel_when:
        parts.append(f"{rel_tag} released {rel_when}")
    elif rel_tag:
        parts.append(f"latest {rel_tag}")
    return " · ".join(parts) if len(parts) > 1 else ""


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
    raw_receipts = raw.get("receipts")
    if isinstance(raw_receipts, list) and raw_receipts:
        receipts = [
            {
                "label": _receipt_label(str(r.get("url", "")), i + 1)
                if (not r.get("label") or str(r.get("label")).strip().lower() == "source")
                else strip_markdown_plain(r.get("label")),
                "url": str(r.get("url", "")),
            }
            for i, r in enumerate(raw_receipts)
            if r.get("url")
        ]
    else:
        receipts = [{"label": _receipt_label(u, i + 1), "url": u} for i, u in enumerate(receipt_urls)]

    artifacts = list(raw.get("artifacts", []))
    has_verified = any(bool(a.get("verified")) for a in artifacts)
    try_it_url: str | None = None
    if (has_verified or raw.get("try_it")) and receipt_urls:
        try_it_url = receipt_urls[0]

    custom_banner = raw.get("illustration_url")
    banner_url = str(custom_banner) if custom_banner else f"{asset_base_url.rstrip('/')}/{cat_style.asset}"

    since = raw.get("update_since")
    update_tag = f"UPDATE · NEW SINCE {str(since).upper()}" if since else ""

    repo_meta = raw.get("repo_meta") or raw.get("repoMeta")
    repo_receipt_line = format_repo_receipt_line(repo_meta if isinstance(repo_meta, dict) else None)

    return {
        "article_id": str(raw.get("article_id", raw.get("id", anchor))),
        "anchor": anchor,
        "category": category,
        "cat_bg": cat_style.bg,
        "cat_fg": cat_style.fg,
        "banner_url": banner_url,
        "title": strip_markdown_plain(raw.get("title", "")),
        "url": str(raw.get("url") or (receipt_urls[0] if receipt_urls else "#")),
        "signal_score": score,
        "signal_label": strip_markdown_plain(sig_label),
        "signal_cells": theme.signal_cells(score),
        "sig_fill": sig_style.fill,
        "sig_bg": sig_style.bg,
        "sig_fg": sig_style.fg,
        "blurb": truncate_words(raw.get("blurb", ""), max_words=75),
        "lens_line": strip_markdown_plain(raw.get("lens_line", "")),
        "receipts": receipts,
        "repo_receipt_line": repo_receipt_line,
        "try_it_url": try_it_url,
        "update_tag": strip_markdown_plain(update_tag),
        "source": strip_markdown_plain(raw.get("source") or (receipts[0]["label"] if receipts else "Primary")),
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
    inline_css: bool = True,
    unsubscribe_url: str | None = None,
    preferences_url: str | None = None,
    feedback_base_url: str | None = None,
    asset_base_url: str | None = None,
    theme: BrandTheme | None = None,
    weekly_chart_url: str | None = None,
    weekly_chart_alt: str = "",
    is_first_email: bool = False,
) -> tuple[str, str]:
    """Render `(html, text)` for 'The Proof Receipt' newsletter using Jinja2 + Node MJML."""
    _ = inline_css
    settings = get_settings()
    t = theme or load_brand_theme(settings.config_dir)
    base_url = (asset_base_url or settings.site_base_url).rstrip("/")
    issue_date = str(issue.get("issue_date", "2026-12-31"))
    persona_label = strip_markdown_plain(issue.get("persona_label") or "Engineer")
    web_issue_url = f"{base_url}/archive/{issue_date}/"

    raw_items = list(issue.get("items", []))
    prepared = [
        _prepare_story(it, anchor=f"story-{i + 1}", theme=t, asset_base_url=base_url)
        for i, it in enumerate(raw_items)
    ]

    # Featured story = explicit read_one match, else highest-signal item
    read_one_title = strip_markdown_plain(issue.get("read_one_title", ""))
    featured_idx = 0
    for idx, st in enumerate(prepared):
        if read_one_title and st["title"].lower() == read_one_title.lower():
            featured_idx = idx
            break
    featured = prepared[featured_idx] if prepared else None
    remaining_all = [st for idx, st in enumerate(prepared) if idx != featured_idx]

    # Layout rule E4: 1 featured -> at most 4 full stories -> rest auto-folded into quick_hits!
    raw_hits = list(issue.get("quick_hits", []))
    full_stories = remaining_all[:4]
    overflow_hits = [
        {
            "category": st["category"],
            "title": st["title"],
            "url": st["url"],
            "signal_score": st["signal_score"],
            "source": st["receipts"][0]["label"] if st["receipts"] else st["source"],
        }
        for st in remaining_all[4:]
    ]
    all_raw_hits = [*raw_hits, *overflow_hits]

    # Group full stories by category (header rendered once per group; chip stays on each story)
    grouped_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for st in full_stories:
        grouped_map[st["category"]].append(st)
    category_groups = [
        {
            "category": cat,
            "cat_fg": t.category_style(cat).fg,
            "stories": stories,
        }
        for cat, stories in grouped_map.items()
    ]

    # Today at a glance (3-5 rows) — link to web archive anchors because Gmail ignores #anchors
    glance_source = prepared[:5]
    glance_items = [
        {
            "num": f"{i + 1:02d}",
            "title": st["title"],
            "web_url": f"{web_issue_url}#{st['anchor']}",
            "signal_score": st["signal_score"],
            "sig_bg": st["sig_bg"],
            "sig_fg": st["sig_fg"],
        }
        for i, st in enumerate(glance_source)
    ]

    # By the numbers: show ONLY with EXACTLY 3 source-verified figures; else hide strip.
    raw_stats = list(issue.get("stats", []))
    stat_tiles = (
        [
            {
                "value": strip_markdown_plain(s.get("value", "")),
                "label": strip_markdown_plain(s.get("label", "")),
                "bg": t.stat_tiles[i % len(t.stat_tiles)]["bg"],
                "fg": t.stat_tiles[i % len(t.stat_tiles)]["fg"],
            }
            for i, s in enumerate(raw_stats)
        ]
        if len(raw_stats) == 3
        else []
    )

    # Quick hits (2-column pairs)
    hits = [
        {
            "category": str(h.get("category") or "Open Source"),
            "cat_fg": t.category_style(str(h.get("category") or "Open Source")).fg,
            "title": strip_markdown_plain(h.get("title", "")),
            "url": str(h.get("url", "#")),
            "signal_score": int(h.get("signal_score", 0)),
            "source": strip_markdown_plain(h.get("source") or _receipt_label(str(h.get("url", "")))),
        }
        for h in all_raw_hits
    ]
    quick_hit_rows = [hits[i : i + 2] for i in range(0, len(hits), 2)]

    # Promise ledger strip (shown only when real promises exist)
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

    # Honest counts for masthead subline & monospace receipt strip
    verified_count = sum(
        1 for st in prepared if "shipped" in st["signal_label"].lower() or "research" in st["signal_label"].lower()
    )
    rumor_count = sum(1 for st in prepared if "rumor" in st["signal_label"].lower())
    self_reported_count = int(issue.get("self_reported_count", 0))
    dropped_count = int(issue.get("dropped_count", 0))
    reading_minutes = estimate_reading_minutes(issue)
    issue_num = int(issue.get("issue_number", 1))
    issue_number_padded = f"{issue_num:03d}"

    story_total = len(prepared) + len(raw_hits)
    subline = f"{story_total} stories · {dropped_count} dropped · {reading_minutes} min read"
    meta_strip = (
        f"VERIFIED {verified_count} · SELF-REPORTED {self_reported_count} · "
        f"RUMOR {rumor_count} · {persona_label.upper()} EDITION"
    )

    show_welcome_strip = (issue_num == 1) or bool(is_first_email)
    signal_legend = [
        {"label": "Verified", "bg": t.signal_style("Shipped & verifiable").bg, "fg": t.signal_style("Shipped & verifiable").fg},
        {"label": "Announced", "bg": t.signal_style("Announced, not available").bg, "fg": t.signal_style("Announced, not available").fg},
        {"label": "Research", "bg": t.signal_style("Research result").bg, "fg": t.signal_style("Research result").fg},
        {"label": "Single-source", "bg": t.signal_style("Single-source / rumor").bg, "fg": t.signal_style("Single-source / rumor").fg},
    ]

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
        "show_welcome_strip": show_welcome_strip,
        "signal_legend": signal_legend,
        "web_issue_url": web_issue_url,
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
        "scorecard_url": f"{base_url}/scorecard/",
        "preferences_url": preferences_url or "{{MANAGE_URL}}",
        "unsubscribe_url": unsubscribe_url or "{{UNSUB_URL}}",
        "feedback_base_url": feedback_base_url or "{{FEEDBACK_URL}}",
    }

    env = _get_env()
    mjml_source = env.get_template("daily.mjml.j2").render(**context)
    html_out = compile_mjml(mjml_source, minify=True, max_bytes=t.max_html_bytes)
    text_out = env.get_template("daily.txt.j2").render(**context)

    assert_no_raw_artifacts(text_out)
    assert_no_raw_artifacts(html_out)
    return html_out, text_out
