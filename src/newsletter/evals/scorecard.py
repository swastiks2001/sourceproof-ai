"""Public scorecard generator (Markdown + HTML) — never exposes secrets or subscriber data."""

from __future__ import annotations

from collections import Counter
from html import escape
from typing import Any

from newsletter.evals.heal import HealOutcome
from newsletter.evals.judge import overall_item_mean


def build_scorecard_data(
    *,
    issue_date: str,
    product_name: str,
    stories_considered: int,
    outcome: HealOutcome,
    models: dict[str, str],
    prompt_versions: dict[str, str],
    per_source_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Assemble safe, public scorecard metrics for an issue."""
    scores = list(outcome.scores_by_id.values())
    avg_faith = round(sum(s.faithfulness for s in scores) / len(scores), 2) if scores else 0.0
    avg_signal_honesty = round(sum(s.signal_honesty for s in scores) / len(scores), 2) if scores else 0.0
    avg_newsworthiness = round(sum(s.newsworthiness for s in scores) / len(scores), 2) if scores else 0.0
    avg_clarity = round(sum(s.clarity for s in scores) / len(scores), 2) if scores else 0.0
    signal_dist = Counter(str(it.get("signal_label", "Unknown")) for it in outcome.kept_items)

    suspicious_leniency = bool(scores) and all(overall_item_mean(s) >= 5.0 for s in scores)
    quality_flags: list[str] = []
    if suspicious_leniency:
        quality_flags.append("suspicious leniency")

    return {
        "issue_date": issue_date,
        "product_name": product_name,
        "status": outcome.status,
        "stories_considered": stories_considered,
        "per_source_counts": dict(per_source_counts or {}),
        "items_published": len(outcome.kept_items),
        "items_dropped": len(outcome.dropped_items),
        "overall_score": outcome.overall_score,
        "faithfulness_avg": avg_faith,
        "signal_honesty_avg": avg_signal_honesty,
        "newsworthiness_avg": avg_newsworthiness,
        "clarity_avg": avg_clarity,
        "suspicious_leniency": suspicious_leniency,
        "quality_flags": quality_flags,
        "heal_iterations": outcome.iterations_used,
        "heal_actions": [
            {"article_id": a.article_id, "iteration": a.iteration, "action": a.action, "reason": a.reason}
            for a in outcome.actions
        ],
        "dropped_reasons": [
            {"title": str(d.get("title", "")), "reason": str(d.get("drop_reason", ""))}
            for d in outcome.dropped_items
        ],
        "signal_distribution": dict(signal_dist),
        "models": dict(models),
        "prompt_versions": dict(prompt_versions),
    }


def render_scorecard_html(data: dict[str, Any]) -> str:
    """Render a standalone, clean public scorecard HTML page."""
    rows_actions = "".join(
        f"<tr><td>{escape(str(a['iteration']))}</td><td>{escape(a['action'])}</td>"
        f"<td>{escape(a['article_id'])}</td><td>{escape(a['reason'])}</td></tr>"
        for a in data.get("heal_actions", [])
    ) or "<tr><td colspan='4'>No heal actions required.</td></tr>"

    rows_models = "".join(
        f"<tr><td>{escape(k)}</td><td><code>{escape(v)}</code></td></tr>"
        for k, v in data.get("models", {}).items()
    )
    rows_prompts = "".join(
        f"<tr><td>{escape(k)}</td><td><code>{escape(v)}</code></td></tr>"
        for k, v in data.get("prompt_versions", {}).items()
    )
    signal_pills = " ".join(
        f"<li><strong>{escape(k)}:</strong> {v}</li>"
        for k, v in data.get("signal_distribution", {}).items()
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Open Scorecard — {escape(data['issue_date'])} — {escape(data['product_name'])}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 820px; margin: 32px auto; padding: 0 20px; color: #0f172a; line-height: 1.5; }}
    h1, h2 {{ letter-spacing: -0.02em; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 20px 0; }}
    .card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; }}
    .card .val {{ font-size: 24px; font-weight: 700; margin-top: 4px; }}
    table {{ width: 100%; border-collapse: collapse; margin: 12px 0 24px 0; font-size: 14px; }}
    th, td {{ text-align: left; border-bottom: 1px solid #e2e8f0; padding: 8px; vertical-align: top; }}
    th {{ background: #f1f5f9; }}
  </style>
</head>
<body>
  <h1>Open Scorecard &middot; {escape(data['issue_date'])}</h1>
  <p>Public quality audit for <strong>{escape(data['product_name'])}</strong>. Status: <strong>{escape(data['status'])}</strong>.</p>
  <div class="grid">
    <div class="card"><div>Stories Considered</div><div class="val">{data['stories_considered']}</div></div>
    <div class="card"><div>Published</div><div class="val">{data['items_published']}</div></div>
    <div class="card"><div>Dropped</div><div class="val">{data['items_dropped']}</div></div>
    <div class="card"><div>Overall Score</div><div class="val">{data['overall_score']}/5</div></div>
    <div class="card"><div>Faithfulness Avg</div><div class="val">{data['faithfulness_avg']}/5</div></div>
    <div class="card"><div>Signal Honesty Avg</div><div class="val">{data['signal_honesty_avg']}/5</div></div>
  </div>
  <h2>Signal Distribution</h2>
  <ul>{signal_pills or "<li>None</li>"}</ul>
  <h2>Heal Actions ({data['heal_iterations']} iterations)</h2>
  <table><thead><tr><th>Iter</th><th>Action</th><th>Item</th><th>Reason</th></tr></thead><tbody>{rows_actions}</tbody></table>
  <h2>Models Used</h2>
  <table><thead><tr><th>Role</th><th>Model</th></tr></thead><tbody>{rows_models}</tbody></table>
  <h2>Prompt Versions</h2>
  <table><thead><tr><th>Prompt</th><th>Version</th></tr></thead><tbody>{rows_prompts}</tbody></table>
</body>
</html>
"""
