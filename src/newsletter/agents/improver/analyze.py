"""Analyze 4 weeks of eval scores, failure tags, feedback, source health, and hindsight correlation."""

from __future__ import annotations

from collections import Counter
from typing import Any

from newsletter.evals.calibration import spearman_correlation


def analyze_history(
    *,
    eval_items: list[dict[str, Any]],
    source_health: list[dict[str, Any]],
    hindsight_pairs: list[tuple[float, float]],
    reader_feedback: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Produce a structured diagnostic summary for the `improver` role."""
    tag_counts: Counter[str] = Counter()
    for item in eval_items:
        tag_counts.update(item.get("failure_tags") or [])

    unhealthy_sources = [
        {"source_name": s.get("source_name"), "status": s.get("status"), "failures": s.get("consecutive_failures")}
        for s in source_health
        if s.get("status") in {"degraded", "disabled"}
    ]

    downvotes = [f for f in (reader_feedback or []) if int(f.get("vote", 0)) < 0]
    launch_scores = [p[0] for p in hindsight_pairs]
    adoption_scores = [p[1] for p in hindsight_pairs]
    rho = spearman_correlation(launch_scores, adoption_scores) if len(hindsight_pairs) >= 2 else 0.0

    return {
        "eval_item_count": len(eval_items),
        "top_failure_tags": tag_counts.most_common(5),
        "unhealthy_sources": unhealthy_sources,
        "negative_feedback_count": len(downvotes),
        "hindsight_rank_correlation": rho,
    }
