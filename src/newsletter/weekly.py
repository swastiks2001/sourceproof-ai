"""Weekly edition builder and renderer."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from premailer import transform

from newsletter.config import get_settings

TEMPLATES_DIR = Path(__file__).parent / "render" / "templates"


def render_weekly_edition(
    *,
    issue_date: str | None = None,
    loudest_vs_adopted: dict[str, list[dict[str, Any]]],
    promise_summary: dict[str, list[dict[str, Any]]],
    top_threads: list[dict[str, Any]],
    inline_css: bool = True,
) -> tuple[str, str]:
    """Render `(html, text)` for the Sunday weekly intelligence edition."""
    settings = get_settings()
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    context = {
        "product_name": settings.product_name,
        "product_tagline": settings.product_tagline,
        "issue_date": issue_date or datetime.now(UTC).strftime("%Y-%m-%d"),
        "loudest_vs_adopted": loudest_vs_adopted,
        "promise_summary": promise_summary,
        "top_threads": top_threads,
    }
    html_raw = env.get_template("weekly.html.j2").render(**context)
    html_out = transform(html_raw, disable_leftover_css=True) if inline_css else html_raw
    text_out = env.get_template("weekly.txt.j2").render(**context)
    return html_out, text_out
