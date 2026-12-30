"""Offline eval runner over `evals/datasets/golden.jsonl`."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from newsletter.evals.judge import item_passed_judge, judge_items_batch, overall_item_mean
from newsletter.evals.rubric import load_eval_thresholds
from newsletter.llm.client import LLMClient


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Load JSONL dataset rows."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def check_regression(
    candidate: dict[str, Any],
    baseline: dict[str, Any],
    *,
    tolerance: float = 0.1,
) -> tuple[bool, list[str]]:
    """Return `(passed, reasons)` ensuring faithfulness/signal_honesty never drop."""
    reasons: list[str] = []
    for strict_key in ("faithfulness_avg", "signal_honesty_avg"):
        if strict_key in baseline and float(candidate.get(strict_key, 0.0)) < float(baseline[strict_key]):
            reasons.append(f"{strict_key} dropped ({candidate.get(strict_key)} < {baseline[strict_key]})")
    for key in ("overall_score", "pass_rate"):
        if key in baseline and float(candidate.get(key, 0.0)) < float(baseline[key]) - tolerance:
            reasons.append(f"{key} regressed beyond tolerance ({candidate.get(key)} < {baseline[key]} - {tolerance})")
    return (len(reasons) == 0), reasons


def run_offline_eval(
    dataset_path: Path,
    *,
    client: LLMClient | None = None,
    prompt_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run Gate 2 judge evaluation over a golden JSONL dataset and return aggregate metrics."""
    rows = load_jsonl(dataset_path)
    if not rows:
        return {
            "count": 0,
            "overall_score": 0.0,
            "faithfulness_avg": 0.0,
            "signal_honesty_avg": 0.0,
            "pass_rate": 0.0,
            "failure_tags": {},
            "llm_calls": 0,
        }

    llm = client or LLMClient()
    thresholds = load_eval_thresholds()
    scores = judge_items_batch(rows, client=llm, prompt_overrides=prompt_overrides)
    tag_counts: Counter[str] = Counter()
    passed = 0
    for s in scores:
        if item_passed_judge(s, thresholds):
            passed += 1
        tag_counts.update(s.failure_tags)

    n = max(len(scores), 1)
    return {
        "count": len(scores),
        "overall_score": round(sum(overall_item_mean(s) for s in scores) / n, 2),
        "faithfulness_avg": round(sum(s.faithfulness for s in scores) / n, 2),
        "signal_honesty_avg": round(sum(s.signal_honesty for s in scores) / n, 2),
        "pass_rate": round(passed / n, 4),
        "failure_tags": dict(tag_counts),
        "llm_calls": llm.tracker.total_calls,
    }
