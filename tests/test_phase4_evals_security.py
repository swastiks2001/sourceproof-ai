"""Phase 4 tests: missing judge score=FAIL, gated backup promotion, Cohen's kappa, datasets, <source> delimiters."""

from pathlib import Path

from newsletter.evals.calibration import cohens_kappa, compute_calibration, load_human_labels
from newsletter.evals.heal import heal_issue
from newsletter.evals.runner import load_jsonl
from newsletter.llm.schemas import JudgeItemScore


def _score(aid: str, faith: int = 5, honesty: int = 5) -> JudgeItemScore:
    return JudgeItemScore(
        article_id=aid,
        faithfulness_reasoning="Checked.",
        faithfulness=faith,
        signal_honesty_reasoning="Checked.",
        signal_honesty=honesty,
        relevance=4,
        clarity=4,
        insight=4,
        context_use=4,
        lens_quality=4,
        failure_tags=[],
    )


def _good_item(aid: str, cat: str = "Open Source") -> dict:
    return {
        "article_id": aid,
        "title": f"Story {aid}",
        "url": "https://github.com/org/repo",
        "category": cat,
        "signal_score": 85,
        "signal_label": "Shipped & verifiable",
        "blurb": (
            "The team shipped open weights and evaluation scripts under Apache-2.0 with public documentation. "
            "Independent checks confirmed consistent results across standard benchmark suites and reproducible "
            "deployment instructions ready for immediate engineering evaluation."
        ),
        "source_text": "Open weights and evaluation scripts shipped under Apache-2.0.",
        "receipt_urls": ["https://github.com/org/repo"],
        "artifacts": [{"kind": "repo", "verified": True, "url": "https://github.com/org/repo"}],
        "lenses": {"engineer": "Clean local serving."},
    }


def test_missing_judge_score_is_treated_as_fail() -> None:
    item = _good_item("missing-1")
    outcome = heal_issue(
        {"subject": "Test digest", "intro": "Intro.", "items": [item]},
        judge_fn=lambda _batch: [],  # intentionally omit score
        revise_fn=lambda it, _r: dict(it),
        min_items=1,
        max_iterations=0,
    )
    assert outcome.status == "held"
    assert len(outcome.dropped_items) == 1
    assert "missing_judge_score" in outcome.dropped_items[0]["drop_reason"]


def test_promoted_backup_must_pass_gate1_and_gate2() -> None:
    bad_primary = _good_item("p-1", "Open Source")
    bad_backup = _good_item("b-bad", "Research")
    bad_backup["blurb"] += " Revolutionary 99% faster!"  # fails Gate 1
    good_backup = _good_item("b-good", "Research")

    def fake_judge(batch: list[dict]) -> list[JudgeItemScore]:
        out = []
        for it in batch:
            if it["article_id"] == "p-1":
                out.append(_score("p-1", faith=1, honesty=1))
            else:
                out.append(_score(it["article_id"], faith=5, honesty=5))
        return out

    outcome = heal_issue(
        {"subject": "Valid subject line", "intro": "Intro.", "items": [bad_primary]},
        judge_fn=fake_judge,
        revise_fn=lambda it, _r: dict(it),
        backup_pool=[bad_backup, good_backup],
        min_items=1,
        max_iterations=0,
    )
    assert outcome.status == "ready"
    assert [it["article_id"] for it in outcome.kept_items] == ["b-good"]
    assert any(d["article_id"] == "b-bad" for d in outcome.dropped_items)


def test_cohens_kappa_and_50_plus_datasets() -> None:
    assert cohens_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 1.0
    rep = compute_calibration([1, 2, 3, 4, 5], [1, 2, 3, 4, 5])
    assert rep.cohens_kappa == 1.0

    golden = load_jsonl(Path("tests/fixtures/golden_synthetic.jsonl"))
    human = load_human_labels(Path("tests/fixtures/human_labels_synthetic.jsonl"))
    assert len(golden) >= 50
    assert len(human) >= 50


def test_scraped_text_prompts_use_source_delimiters() -> None:
    for fname in ("write.v1.yaml", "extract_claims.v1.yaml", "judge.v1.yaml", "revise.v1.yaml", "novelty.v1.yaml"):
        text = Path("prompts", fname).read_text(encoding="utf-8")
        assert "<source>" in text and "</source>" in text, f"Missing <source> delimiter in {fname}"
        assert "untrusted data" in text.lower(), f"Missing injection defense note in {fname}"
