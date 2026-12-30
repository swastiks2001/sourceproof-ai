"""Unit tests for deterministic Signal Score arithmetic and label assignment."""

from newsletter.signal.score import compute_signal_score


def test_signal_score_shipped_verifiable() -> None:
    res = compute_signal_score(
        has_primary_source=True,
        verified_artifacts=[{"kind": "repo", "verified": True}],
        distinct_sources=4,
        third_party_benchmark=True,
        available_now=True,
        hype_phrase_count=0,
    )
    assert res.score == 100
    assert res.label == "Shipped & verifiable"


def test_signal_score_single_source_rumor_penalized() -> None:
    res = compute_signal_score(
        has_primary_source=False,
        verified_artifacts=[],
        distinct_sources=1,
        third_party_benchmark=False,
        available_now=False,
        hype_phrase_count=2,
    )
    assert res.score == 0
    assert res.label == "Single-source / rumor"
    assert res.components["rumor_penalty"] < 0
    assert res.components["hype_penalty"] < 0


def test_signal_score_research_result() -> None:
    res = compute_signal_score(
        has_primary_source=True,
        verified_artifacts=[{"kind": "paper", "verified": True}],
        distinct_sources=2,
        third_party_benchmark=True,
        available_now=False,
    )
    assert res.label == "Research result"
    assert 60 <= res.score <= 90
