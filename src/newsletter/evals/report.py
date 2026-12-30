"""Markdown eval report writer for offline runs and PR comments."""

from __future__ import annotations

from typing import Any


def format_eval_report_md(
    metrics: dict[str, Any],
    *,
    title: str = "Offline Eval Report",
    baseline: dict[str, Any] | None = None,
) -> str:
    """Render an offline eval summary as Markdown."""
    lines = [
        f"# {title}",
        "",
        "| Metric | Value | Baseline | Delta |",
        "|---|---:|---:|---:|",
    ]
    for key in ("overall_score", "faithfulness_avg", "signal_honesty_avg", "pass_rate"):
        val = float(metrics.get(key, 0.0))
        if baseline and key in baseline:
            base_val = float(baseline[key])
            delta = val - base_val
            lines.append(f"| `{key}` | {val:.2f} | {base_val:.2f} | {delta:+.2f} |")
        else:
            lines.append(f"| `{key}` | {val:.2f} | - | - |")

    lines.extend(["", f"**LLM calls:** {metrics.get('llm_calls', 0)}"])
    tags = metrics.get("failure_tags", {})
    if tags:
        lines.extend(["", "## Failure Tag Counts"])
        for tag, count in sorted(tags.items(), key=lambda kv: -kv[1]):
            lines.append(f"- `{tag}`: {count}")
    return "\n".join(lines) + "\n"
