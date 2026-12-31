"""Bounded auto-heal loop: revise failing items, drop & promote replacements, or hold issue."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from newsletter.evals.checks import Gate1Report, run_gate1
from newsletter.evals.judge import item_passed_judge, overall_item_mean
from newsletter.evals.rubric import EvalThresholds, load_eval_thresholds
from newsletter.llm.schemas import JudgeItemScore


@dataclass
class HealAction:
    """Audit record for a single heal action shown in the public scorecard."""

    article_id: str
    iteration: int
    action: str  # revised | kept | dropped | promoted
    reason: str


@dataclass
class HealOutcome:
    """Final result of running Gate 1 + Gate 2 + bounded auto-heal."""

    status: str  # ready | held
    kept_items: list[dict[str, Any]]
    dropped_items: list[dict[str, Any]]
    actions: list[HealAction] = field(default_factory=list)
    scores_by_id: dict[str, JudgeItemScore] = field(default_factory=dict)
    overall_score: float = 0.0
    iterations_used: int = 0
    gate1_report: Gate1Report | None = None
    hold_reason: str = ""


def heal_issue(
    issue: dict[str, Any],
    *,
    judge_fn: Callable[[list[dict[str, Any]]], list[JudgeItemScore]],
    revise_fn: Callable[[dict[str, Any], str], dict[str, Any]],
    backup_pool: list[dict[str, Any]] | None = None,
    min_items: int = 5,
    max_iterations: int = 2,
    thresholds: EvalThresholds | None = None,
) -> HealOutcome:
    """Run bounded auto-heal over items: revise failing -> re-judge -> drop & promote -> hold if needed."""
    th = thresholds or load_eval_thresholds()
    items = list(issue.get("items", []))
    backups = list(backup_pool or [])
    dropped: list[dict[str, Any]] = []
    actions: list[HealAction] = []
    scores_by_id: dict[str, JudgeItemScore] = {}
    iterations_used = 0
    gate1_final: Gate1Report | None = None

    for iteration in range(max_iterations + 1):
        iterations_used = iteration
        temp_issue = {**issue, "items": items}
        gate1 = run_gate1(temp_issue)
        gate1_final = gate1
        gate1_failed_ids = gate1.failed_article_ids()
        gate1_reasons: dict[str, list[str]] = {}
        for chk in gate1.failed_checks:
            if chk.article_id:
                gate1_reasons.setdefault(chk.article_id, []).append(f"{chk.check_name}: {chk.reason}")

        judged = judge_fn(items)
        scores_by_id = {s.article_id: s for s in judged}

        failing: list[tuple[int, dict[str, Any], str]] = []
        for idx, item in enumerate(items):
            aid = str(item.get("article_id", item.get("id", "")))
            reasons = list(gate1_reasons.get(aid, []))
            j_score = scores_by_id.get(aid)
            if j_score is None:
                reasons.append("missing_judge_score: Judge did not return a score for this item (treated as FAIL).")
            elif not item_passed_judge(j_score, th):
                reasons.append(
                    f"judge(faithfulness={j_score.faithfulness}, signal_honesty={j_score.signal_honesty}, "
                    f"tags={j_score.failure_tags}): {j_score.faithfulness_reasoning}"
                )
            if reasons:
                failing.append((idx, item, "; ".join(reasons)))

        if not failing:
            break

        if iteration < max_iterations:
            for idx, item, reason in failing:
                aid = str(item.get("article_id", item.get("id", "")))
                revised = revise_fn(item, reason)
                revised["status"] = "revised"
                items[idx] = revised
                actions.append(
                    HealAction(article_id=aid, iteration=iteration + 1, action="revised", reason=reason)
                )
        else:
            # Final pass: drop items that still fail and promote replacements if available.
            fail_ids = {str(it.get("article_id", it.get("id", ""))) for _, it, _ in failing}
            fail_reason_map = {str(it.get("article_id", it.get("id", ""))): r for _, it, r in failing}
            new_kept: list[dict[str, Any]] = []
            for item in items:
                aid = str(item.get("article_id", item.get("id", "")))
                if aid in fail_ids or aid in gate1_failed_ids:
                    item_copy = dict(item)
                    item_copy["status"] = "dropped"
                    item_copy["drop_reason"] = fail_reason_map.get(aid, "Failed quality gate")
                    dropped.append(item_copy)
                    actions.append(
                        HealAction(
                            article_id=aid,
                            iteration=iteration,
                            action="dropped",
                            reason=item_copy["drop_reason"],
                        )
                    )
                    # Promoted backups MUST pass BOTH Gate 1 and Gate 2 before entering kept_items.
                    while backups:
                        candidate = dict(backups.pop(0))
                        c_aid = str(candidate.get("article_id", candidate.get("id", "")))
                        c_g1 = run_gate1({**issue, "items": [candidate]})
                        c_g1_fail = [c for c in c_g1.failed_checks if c.article_id == c_aid]
                        c_scores = judge_fn([candidate])
                        c_score_map = {s.article_id: s for s in c_scores}
                        c_j = c_score_map.get(c_aid)
                        if not c_g1_fail and c_j is not None and item_passed_judge(c_j, th):
                            candidate["status"] = "promoted"
                            new_kept.append(candidate)
                            scores_by_id[c_aid] = c_j
                            actions.append(
                                HealAction(
                                    article_id=c_aid,
                                    iteration=iteration,
                                    action="promoted",
                                    reason="Passed Gate 1 + Gate 2; replaced dropped item",
                                )
                            )
                            break
                        candidate["status"] = "dropped"
                        candidate["drop_reason"] = "Backup candidate failed Gate 1 or Gate 2"
                        dropped.append(candidate)
                        actions.append(
                            HealAction(
                                article_id=c_aid,
                                iteration=iteration,
                                action="dropped",
                                reason=candidate["drop_reason"],
                            )
                        )
                else:
                    new_kept.append(item)
            items = new_kept

    item_means = [
        overall_item_mean(scores_by_id[str(it.get("article_id", it.get("id", "")))])
        for it in items
        if str(it.get("article_id", it.get("id", ""))) in scores_by_id
    ]
    overall = round(sum(item_means) / len(item_means), 2) if item_means else 0.0

    hold_reason = ""
    status = "ready"
    if len(items) < min_items:
        status = "held"
        hold_reason = f"Only {len(items)} items passed quality gates (minimum {min_items})."
    elif overall < th.issue_overall_min:
        status = "held"
        hold_reason = f"Overall score {overall} below threshold {th.issue_overall_min}."

    return HealOutcome(
        status=status,
        kept_items=items,
        dropped_items=dropped,
        actions=actions,
        scores_by_id=scores_by_id,
        overall_score=overall,
        iterations_used=iterations_used,
        gate1_report=gate1_final,
        hold_reason=hold_reason,
    )
