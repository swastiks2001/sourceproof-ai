"""Gate 2 — LLM-as-a-judge evaluation with optional cross-family `judge_2`."""

from __future__ import annotations

import json
import random
from typing import Any

from newsletter.evals.rubric import EvalThresholds, load_eval_thresholds
from newsletter.llm.client import LLMClient
from newsletter.llm.prompts import get_active_prompt
from newsletter.llm.schemas import JudgeBatchOutput, JudgeItemScore


def merge_judge_scores(primary: JudgeItemScore, secondary: JudgeItemScore) -> JudgeItemScore:
    """Combine primary and secondary judge scores: faithfulness/signal/newsworthiness=min, style=mean."""
    tags = sorted(set(primary.failure_tags) | set(secondary.failure_tags))
    return JudgeItemScore(
        article_id=primary.article_id,
        claim_checks=primary.claim_checks,
        faithfulness_reasoning=f"[J1] {primary.faithfulness_reasoning} | [J2] {secondary.faithfulness_reasoning}",
        faithfulness=min(primary.faithfulness, secondary.faithfulness),
        signal_honesty_reasoning=f"[J1] {primary.signal_honesty_reasoning} | [J2] {secondary.signal_honesty_reasoning}",
        signal_honesty=min(primary.signal_honesty, secondary.signal_honesty),
        newsworthiness_reasoning=f"[J1] {primary.newsworthiness_reasoning} | [J2] {secondary.newsworthiness_reasoning}".strip(" |"),
        newsworthiness=min(primary.newsworthiness, secondary.newsworthiness),
        relevance=round((primary.relevance + secondary.relevance) / 2),
        clarity=round((primary.clarity + secondary.clarity) / 2),
        insight=round((primary.insight + secondary.insight) / 2),
        context_use=round((primary.context_use + secondary.context_use) / 2),
        lens_quality=round((primary.lens_quality + secondary.lens_quality) / 2),
        failure_tags=tags,  # type: ignore[arg-type]
    )


def item_passed_judge(score: JudgeItemScore, thresholds: EvalThresholds | None = None) -> bool:
    """Return True if a single judged item meets all configured thresholds."""
    th = thresholds or load_eval_thresholds()
    return (
        score.faithfulness >= th.faithfulness_min
        and score.signal_honesty >= th.signal_honesty_min
        and score.newsworthiness >= th.newsworthiness_min
        and score.relevance >= th.default_metric_min
        and score.clarity >= th.default_metric_min
        and score.insight >= th.default_metric_min
        and score.context_use >= th.default_metric_min
        and score.lens_quality >= th.default_metric_min
    )


def overall_item_mean(score: JudgeItemScore) -> float:
    """Mean of all 8 item-level rubric metrics including newsworthiness."""
    vals = [
        score.faithfulness,
        score.signal_honesty,
        score.newsworthiness,
        score.relevance,
        score.clarity,
        score.insight,
        score.context_use,
        score.lens_quality,
    ]
    return round(sum(vals) / len(vals), 2)


def judge_items_batch(
    items: list[dict[str, Any]],
    *,
    client: LLMClient,
    use_judge_2: bool = False,
    randomize_order: bool = True,
    batch_size: int = 8,
    prompt_overrides: dict[str, str] | None = None,
) -> list[JudgeItemScore]:
    """Evaluate items in a single randomized batch (default size 8) to minimize RPD usage."""
    prompt = get_active_prompt("judge", overrides=prompt_overrides)
    work = list(items)
    if randomize_order:
        random.Random(42).shuffle(work)

    primary_by_id: dict[str, JudgeItemScore] = {}
    secondary_by_id: dict[str, JudgeItemScore] = {}

    for start in range(0, len(work), batch_size):
        chunk = work[start : start + batch_size]
        payload = [
            {
                "article_id": str(it.get("article_id", it.get("id", ""))),
                "title": str(it.get("title", "")),
                "blurb": str(it.get("blurb", "")),
                "signal_score": it.get("signal_score", 0),
                "signal_label": str(it.get("signal_label", "")),
                "lenses": it.get("lenses", {}),
                "source_text": str(it.get("source_text", it.get("content", it.get("summary_raw", ""))))[:2500],
            }
            for it in chunk
        ]
        user_msg = prompt.user.format(items_json=json.dumps(payload, indent=2))
        primary_out = client.invoke_structured(
            role="judge",
            system=prompt.system,
            user=user_msg,
            schema=JudgeBatchOutput,
        )
        for score in primary_out.items:
            primary_by_id[score.article_id] = score

        if use_judge_2 and client.settings.groq_api_key and not client.tracker.should_skip_optional("judge_2"):
            try:
                sec_out = client.invoke_structured(
                    role="judge_2",
                    system=prompt.system,
                    user=user_msg,
                    schema=JudgeBatchOutput,
                    allow_fallback=False,
                )
                for score in sec_out.items:
                    secondary_by_id[score.article_id] = score
            except Exception:
                pass

    merged: list[JudgeItemScore] = []
    for article_id, p_score in primary_by_id.items():
        if article_id in secondary_by_id:
            merged.append(merge_judge_scores(p_score, secondary_by_id[article_id]))
        else:
            merged.append(p_score)
    return merged
