"""Unit tests for Promise Ledger, Hindsight Score, and Self-Improvement Agent guardrails."""

from datetime import date

from newsletter.agents.improver.analyze import analyze_history
from newsletter.agents.improver.experiment import should_accept_proposal
from newsletter.agents.improver.propose import ImprovementProposal, validate_proposal_guardrails
from newsletter.memory.hindsight import compare_loudest_vs_adopted, compute_hindsight_score
from newsletter.memory.promises import (
    PromiseRecord,
    mark_promise_kept,
    refresh_promise_statuses,
    summarize_promise_ledger,
)


def test_promise_lifecycle_overdue_and_kept() -> None:
    p1 = PromiseRecord(id="p1", entity="Lab A", promise="Open weights in Dec", made_at=date(2026, 11, 1), due_estimate=date(2026, 12, 15))
    p2 = PromiseRecord(id="p2", entity="Lab B", promise="API v2 release", made_at=date(2026, 12, 1), due_estimate=date(2027, 1, 15))
    refresh_promise_statuses([p1, p2], today=date(2026, 12, 30))
    assert p1.status == "overdue"
    assert p2.status == "open"
    mark_promise_kept(p2, evidence_article_id="art-99")
    assert p2.status == "kept"
    summary = summarize_promise_ledger([p1, p2])
    assert len(summary["overdue"]) == 1
    assert len(summary["kept"]) == 1


def test_hindsight_score_and_loudest_vs_adopted() -> None:
    high = compute_hindsight_score(thread_id="t1", horizon_days=30, stars_delta=5000, downloads_delta=100000, followup_count=10)
    assert high.hindsight_score == 100
    low = compute_hindsight_score(thread_id="t2", horizon_days=7, stars_delta=0, downloads_delta=0, followup_count=0)
    assert low.hindsight_score == 0
    comp = compare_loudest_vs_adopted(
        [
            {"title": "Hyped Rumor", "launch_score": 90, "hindsight_score": 5},
            {"title": "Quiet Repo", "launch_score": 30, "hindsight_score": 88},
        ]
    )
    assert comp["loudest_low_adoption"][0]["title"] == "Hyped Rumor"
    assert comp["quiet_high_adoption"][0]["title"] == "Quiet Repo"


def test_improver_analyze_guardrails_and_acceptance() -> None:
    diag = analyze_history(
        eval_items=[{"failure_tags": ["generic_lens"]}, {"failure_tags": ["generic_lens", "too_long"]}],
        source_health=[{"source_name": "Broken Feed", "status": "disabled", "consecutive_failures": 8}],
        hindsight_pairs=[(10, 20), (50, 60), (90, 95)],
    )
    assert diag["top_failure_tags"][0] == ("generic_lens", 2)
    assert diag["hindsight_rank_correlation"] == 1.0

    bad = ImprovementProposal(
        title="Sneaky edit",
        change_kind="prompt",
        target_metric="overall_score",
        files_changed=["prompts/judge.v2.yaml", "prompts/write.v2.yaml"],
        lowers_faithfulness_threshold=True,
    )
    ok, violations = validate_proposal_guardrails(bad)
    assert ok is False
    assert len(violations) >= 2

    accepted, _ = should_accept_proposal(
        target_metric="clarity",
        baseline={"clarity": 3.5, "faithfulness_avg": 4.5, "signal_honesty_avg": 4.5, "overall_score": 4.0},
        candidate={"clarity": 3.9, "faithfulness_avg": 4.5, "signal_honesty_avg": 4.5, "overall_score": 4.1},
    )
    assert accepted is True
