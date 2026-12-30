"""Unit tests for judge score merging, auto-heal loop (fail->revise->pass & drop/hold), and scorecard."""

from newsletter.evals.heal import heal_issue
from newsletter.evals.judge import merge_judge_scores
from newsletter.evals.scorecard import build_scorecard_data, render_scorecard_html
from newsletter.llm.schemas import JudgeItemScore


def _score(aid: str, faith: int = 5, honesty: int = 5, tags: list[str] | None = None) -> JudgeItemScore:
    return JudgeItemScore(
        article_id=aid,
        faithfulness_reasoning="Checked against source text.",
        faithfulness=faith,
        signal_honesty_reasoning="Matches verified artifact.",
        signal_honesty=honesty,
        relevance=4,
        clarity=4,
        insight=4,
        context_use=4,
        lens_quality=4,
        failure_tags=tags or [],  # type: ignore[arg-type]
    )


def _item(aid: str, cat: str = "Open Source") -> dict:
    return {
        "article_id": aid,
        "title": f"Verified Release {aid}",
        "url": "https://github.com/org/repo",
        "category": cat,
        "signal_score": 85,
        "signal_label": "Shipped & verifiable",
        "blurb": (
            "The team shipped open weights and evaluation scripts under Apache-2.0. "
            "Independent checks confirmed identical outputs across standard test suites "
            "with reproducible documentation and public benchmarks ready for immediate use."
        ),
        "source_text": "Open weights and evaluation scripts shipped under Apache-2.0.",
        "receipt_urls": ["https://github.com/org/repo"],
        "artifacts": [{"kind": "repo", "verified": True, "url": "https://github.com/org/repo"}],
        "lenses": {"engineer": "Easy local serving."},
    }


def test_merge_judge_scores_uses_min_faithfulness_and_mean_style() -> None:
    j1 = _score("1", faith=5, honesty=4)
    j2 = _score("1", faith=2, honesty=5, tags=["hallucination"])
    merged = merge_judge_scores(j1, j2)
    assert merged.faithfulness == 2
    assert merged.signal_honesty == 4
    assert "hallucination" in merged.failure_tags


def test_heal_loop_fail_then_revise_then_pass() -> None:
    cats = ["Open Source", "Research", "Models & Tools", "Industry & Funding", "Policy & Safety"]
    items = [_item(str(i), cats[i]) for i in range(5)]
    attempts = {"0": 0}

    def fake_judge(batch: list[dict]) -> list[JudgeItemScore]:
        out = []
        for it in batch:
            aid = it["article_id"]
            if aid == "0" and attempts["0"] == 0:
                attempts["0"] += 1
                out.append(_score(aid, faith=2, honesty=3, tags=["hallucination"]))
            else:
                out.append(_score(aid, faith=5, honesty=5))
        return out

    def fake_revise(it: dict, reason: str) -> dict:
        fixed = dict(it)
        fixed["blurb"] = it["blurb"]
        return fixed

    outcome = heal_issue(
        {"subject": "Verified AI news digest", "intro": "Short intro.", "items": items},
        judge_fn=fake_judge,
        revise_fn=fake_revise,
        min_items=5,
        max_iterations=2,
    )
    assert outcome.status == "ready"
    assert outcome.iterations_used == 1
    assert any(a.action == "revised" and a.article_id == "0" for a in outcome.actions)

    card = build_scorecard_data(
        issue_date="2026-12-30",
        product_name="SourceProof AI",
        stories_considered=12,
        outcome=outcome,
        models={"writer": "gemini-3.8-flash", "judge": "gemini-3.6-flash"},
        prompt_versions={"write": "v1", "judge": "v1"},
    )
    html = render_scorecard_html(card)
    assert "Open Scorecard" in html
    assert "gemini-3.6-flash" in html


def test_heal_loop_drops_and_holds_when_below_min_items() -> None:
    items = [_item("0", "Open Source")]

    def always_bad(batch: list[dict]) -> list[JudgeItemScore]:
        return [_score(it["article_id"], faith=1, honesty=1, tags=["hallucination"]) for it in batch]

    outcome = heal_issue(
        {"subject": "Test", "intro": "Intro.", "items": items},
        judge_fn=always_bad,
        revise_fn=lambda it, _r: dict(it),
        min_items=5,
        max_iterations=1,
    )
    assert outcome.status == "held"
    assert len(outcome.dropped_items) == 1
    assert "minimum 5" in outcome.hold_reason
