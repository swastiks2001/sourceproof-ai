"""Unit tests for every Gate 1 deterministic quality check."""

from newsletter.evals.checks import check_item_gate1, run_gate1

DOMAINS = ["github.com", "arxiv.org", "huggingface.co"]
BANNED = ["game-changer", "revolutionary"]


def _good_item(aid: str = "1", cat: str = "Open Source", emb: list[float] | None = None) -> dict:
    blurb = (
        "The team released version 2 open weights under Apache-2.0 with public evaluation scripts "
        "and reproduction documentation. Independent checks confirmed the reported 28% memory drop "
        "across standard long-context benchmark suites without accuracy loss."
    )
    return {
        "article_id": aid,
        "title": f"Release {aid}",
        "url": "https://github.com/org/repo",
        "category": cat,
        "signal_label": "Shipped & verifiable",
        "blurb": blurb,
        "source_text": "Version 2 open weights shipped under Apache-2.0 with a 28% memory drop on long contexts.",
        "receipt_urls": ["https://github.com/org/repo"],
        "artifacts": [{"kind": "repo", "verified": True, "url": "https://github.com/org/repo"}],
        "try_it": "Try it in 5 minutes: run quickstart.py.",
        "lenses": {"engineer": "Drop-in serving lowers setup cost."},
        "embedding": emb or [1.0, 0.0, 0.0],
    }


def test_good_item_passes_all_gate1_checks() -> None:
    item = _good_item()
    results = check_item_gate1(
        item,
        allowed_urls={"https://github.com/org/repo"},
        primary_domains=DOMAINS,
        banned_hype=BANNED,
    )
    assert all(r.passed for r in results), [r for r in results if not r.passed]


def test_gate1_catches_hype_unverified_number_and_try_it() -> None:
    bad = _good_item()
    bad["blurb"] += " This revolutionary release delivers 99% faster speed."
    bad["artifacts"] = []
    bad["signal_label"] = "Shipped & verifiable"
    results = check_item_gate1(
        bad,
        allowed_urls={"https://github.com/org/repo"},
        primary_domains=DOMAINS,
        banned_hype=BANNED,
    )
    failed = {r.check_name for r in results if not r.passed}
    assert "no_banned_hype" in failed
    assert "numbers_grounded" in failed
    assert "signal_label_consistent" in failed
    assert "try_it_verified" in failed


def test_gate1_catches_non_primary_receipt_and_template_var() -> None:
    bad = _good_item()
    bad["receipt_urls"] = ["https://random-blog.example.com/post"]
    bad["blurb"] += " Leftover {{var}}."
    results = check_item_gate1(
        bad,
        allowed_urls={"https://github.com/org/repo", "https://random-blog.example.com/post"},
        primary_domains=DOMAINS,
        banned_hype=BANNED,
    )
    failed = {r.check_name for r in results if not r.passed}
    assert "receipts_primary" in failed
    assert "no_template_vars" in failed


def test_run_gate1_issue_checks_diversity_and_duplicates() -> None:
    items = [_good_item(str(i), "Open Source", [1.0, 0.0, 0.0]) for i in range(5)]
    report = run_gate1({"subject": "Valid factual subject", "intro": "Short intro.", "items": items})
    failed = {r.check_name for r in report.failed_checks}
    assert "category_diversity" in failed
    assert "no_near_duplicates" in failed
