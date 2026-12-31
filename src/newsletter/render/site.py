"""Write real published issues as JSON into the Astro content collection (`site/src/content/issues/`)."""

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
) -> Path:
    """Write a single real issue JSON file consumed at build time by Astro."""
    issues_dir = site_dir / "src" / "content" / "issues"
    issues_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "slug": issue_date,
        "number": f"{issue_number:03d}",
        "date": issue_date,
        "headline": headline,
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
