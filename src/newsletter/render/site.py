"""Static GitHub Pages site generator under `/site`."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any


def _page_shell(title: str, product_name: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{escape(title)} — {escape(product_name)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 820px; margin: 32px auto; padding: 0 20px; color: #0f172a; line-height: 1.55; }}
    header {{ border-bottom: 1px solid #e2e8f0; padding-bottom: 14px; margin-bottom: 24px; }}
    nav a {{ margin-right: 14px; color: #2563eb; text-decoration: none; font-weight: 600; font-size: 14px; }}
    ul {{ padding-left: 20px; }}
    li {{ margin-bottom: 8px; }}
    .card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px 16px; margin-bottom: 12px; }}
  </style>
</head>
<body>
  <header>
    <h1>{escape(product_name)}</h1>
    <nav>
      <a href="/index.html">Home</a>
      <a href="/archive/index.html">Archive</a>
      <a href="/promises.html">Promise Ledger</a>
      <a href="/scorecards/index.html">Scorecards</a>
      <a href="/subscribe.html">Subscribe</a>
    </nav>
  </header>
  {body}
</body>
</html>
"""


def write_issue_site_pages(
    site_dir: Path,
    *,
    product_name: str,
    product_tagline: str,
    issue_date: str,
    issue_html: str,
    scorecard_html: str,
    threads: list[dict[str, Any]] | None = None,
    promises: list[dict[str, Any]] | None = None,
) -> dict[str, Path]:
    """Write archive, scorecard, thread timeline, promises, and index pages under `/site`."""
    archive_dir = site_dir / "archive"
    scorecards_dir = site_dir / "scorecards"
    threads_dir = site_dir / "threads"
    for d in (site_dir, archive_dir, scorecards_dir, threads_dir):
        d.mkdir(parents=True, exist_ok=True)

    archive_file = archive_dir / f"{issue_date}.html"
    archive_file.write_text(issue_html, encoding="utf-8")

    scorecard_file = scorecards_dir / f"{issue_date}.html"
    scorecard_file.write_text(scorecard_html, encoding="utf-8")

    for thread in threads or []:
        tid = str(thread["id"])
        events_html = "".join(
            f"<li><strong>{escape(str(ev.get('event_date', '')))}:</strong> {escape(str(ev.get('what_changed', '')))}</li>"
            for ev in thread.get("events", [])
        ) or "<li>Initial report recorded.</li>"
        t_body = (
            f"<h2>{escape(str(thread.get('title', 'Story Thread')))}</h2>"
            f"<p>Signal: <strong>{thread.get('signal_score', 0)}/100</strong> ({escape(str(thread.get('signal_label', '')))})</p>"
            f"<ul>{events_html}</ul>"
        )
        (threads_dir / f"{tid}.html").write_text(
            _page_shell(str(thread.get("title", "Thread")), product_name, t_body), encoding="utf-8"
        )

    promise_items = "".join(
        f"<div class='card'><strong>{escape(str(p.get('entity', '')))}</strong> "
        f"[{escape(str(p.get('status', 'open')))}]: {escape(str(p.get('promise', '')))}</div>"
        for p in (promises or [])
    ) or "<p>No promises logged yet.</p>"
    promises_file = site_dir / "promises.html"
    promises_file.write_text(
        _page_shell("Promise Ledger", product_name, f"<h2>Promise Ledger</h2>{promise_items}"),
        encoding="utf-8",
    )

    archive_dates = sorted((p.stem for p in archive_dir.glob("*.html") if p.stem != "index"), reverse=True)
    archive_links = "".join(
        f"<li><a href='{d}.html'>{d}</a></li>" for d in archive_dates
    ) or "<li>No issues published yet.</li>"
    (archive_dir / "index.html").write_text(
        _page_shell("Archive", product_name, f"<h2>Issue Archive</h2><ul>{archive_links}</ul>"),
        encoding="utf-8",
    )

    sc_dates = sorted((p.stem for p in scorecards_dir.glob("*.html") if p.stem != "index"), reverse=True)
    sc_links = "".join(
        f"<li><a href='{d}.html'>{d}</a></li>" for d in sc_dates
    ) or "<li>No scorecards published yet.</li>"
    (scorecards_dir / "index.html").write_text(
        _page_shell("Scorecards", product_name, f"<h2>Open Scorecards</h2><ul>{sc_links}</ul>"),
        encoding="utf-8",
    )

    home_body = (
        f"<p><em>{escape(product_tagline)}</em></p>"
        f"<p>Every issue ships with primary-source receipts, a deterministic Signal Score, "
        f"tracked Story Threads, a Promise Ledger, and a public Open Scorecard.</p>"
        f"<h3>Latest Issue</h3><ul><li><a href='archive/{issue_date}.html'>{issue_date}</a> "
        f"(<a href='scorecards/{issue_date}.html'>Open Scorecard</a>)</li></ul>"
    )
    index_file = site_dir / "index.html"
    index_file.write_text(_page_shell("Home", product_name, home_body), encoding="utf-8")

    return {
        "index": index_file,
        "archive": archive_file,
        "scorecard": scorecard_file,
        "promises": promises_file,
    }
