"""Write and load full published issues as JSON in Astro content collection (`site/src/content/issues/`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_issue_json(
    site_dir: Path,
    *,
    issue_date: str,
    issue_number: int,
    headline: str,
    read_minutes: int,
    verified_count: int,
    self_reported_count: int,
    rumor_count: int,
    dropped_count: int,
    stories: list[dict[str, Any]],
    rejected_claims: list[dict[str, Any]] | None = None,
    scorecard: dict[str, Any] | None = None,
    subject: str = "",
    preheader: str = "",
    intro: str = "",
    tldr: list[str] | None = None,
    read_one_title: str = "",
    read_one_reason: str = "",
    glance_items: list[dict[str, Any]] | None = None,
    by_the_numbers: list[dict[str, Any]] | None = None,
    quick_hits: list[dict[str, Any]] | None = None,
    promises: list[dict[str, Any]] | None = None,
) -> Path:
    """Write a complete issue JSON file powering both Astro pages and zero-LLM email re-renders."""
    issues_dir = site_dir / "src" / "content" / "issues"
    issues_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "slug": issue_date,
        "number": f"{issue_number:03d}",
        "date": issue_date,
        "subject": subject or headline,
        "preheader": preheader or intro or headline,
        "headline": headline,
        "intro": intro,
        "tldr": list(tldr or []),
        "readOneTitle": read_one_title,
        "readOneReason": read_one_reason,
        "glanceItems": list(glance_items or []),
        "byTheNumbers": list(by_the_numbers or []),
        "quickHits": list(quick_hits or []),
        "promises": list(promises or []),
        "readMinutes": read_minutes,
        "verifiedCount": verified_count,
        "selfReportedCount": self_reported_count,
        "rumorCount": rumor_count,
        "droppedCount": dropped_count,
        "stories": stories,
        "rejectedClaims": rejected_claims or [],
        "scorecard": scorecard or {},
    }
    dest = issues_dir / f"{issue_date}.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return dest


def load_issue_for_render(site_dir: Path, issue_date: str) -> dict[str, Any]:
    """Load stored issue JSON and adapt it for `render_daily_issue` (0 LLM calls)."""
    path = site_dir / "src" / "content" / "issues" / f"{issue_date}.json"
    if not path.exists():
        raise FileNotFoundError(f"Stored issue JSON not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))

    items: list[dict[str, Any]] = []
    for s in raw.get("stories", []):
        receipts = list(s.get("receipts", []))
        receipt_urls = [str(r["url"]) for r in receipts if r.get("url")]
        lenses = dict(s.get("lenses", {}))
        if not lenses and s.get("lensEngineer"):
            lenses["engineer"] = str(s["lensEngineer"])
        items.append(
            {
                "article_id": str(s.get("id", "")),
                "title": str(s.get("title", "")),
                "url": str(s.get("url") or (receipt_urls[0] if receipt_urls else "#")),
                "category": str(s.get("category", "Open Source")),
                "signal_score": int(s.get("signalScore", 0)),
                "signal_label": str(s.get("signalLabel", "Single-source / rumor")),
                "blurb": str(s.get("blurb", "")),
                "lenses": lenses,
                "lens_line": str(lenses.get("engineer") or s.get("lensEngineer") or ""),
                "receipts": receipts,
                "receipt_urls": receipt_urls,
                "repo_meta": s.get("repoMeta"),
                "artifacts": list(s.get("artifacts", [])),
                "try_it": s.get("tryIt"),
                "update_since": s.get("updateSince"),
                "source": str(s.get("source", "")),
            }
        )

    return {
        "issue_date": str(raw.get("date", issue_date)),
        "issue_number": int(raw.get("number", 1)),
        "subject": str(raw.get("subject") or raw.get("headline") or "SourceProof AI"),
        "masthead_headline": str(raw.get("headline") or raw.get("subject") or "SourceProof AI"),
        "preheader": str(raw.get("preheader") or raw.get("intro") or raw.get("headline") or ""),
        "intro": str(raw.get("intro") or ""),
        "tldr": list(raw.get("tldr", [])),
        "read_one_title": str(raw.get("readOneTitle") or ""),
        "read_one_reason": str(raw.get("readOneReason") or ""),
        "stats": list(raw.get("byTheNumbers", [])),
        "quick_hits": list(raw.get("quickHits", [])),
        "promises": list(raw.get("promises", [])),
        "self_reported_count": int(raw.get("selfReportedCount", 0)),
        "dropped_count": int(raw.get("droppedCount", 0)),
        "items": items,
    }
