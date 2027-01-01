"""Unit tests for judge calibration and offline eval regression gating."""

from newsletter.evals.calibration import compute_calibration, spearman_correlation
from newsletter.evals.runner import check_regression


def test_spearman_and_calibration() -> None:
    human = [5, 4, 2, 5, 3]
    judge = [5, 4, 2, 4, 3]
    assert spearman_correlation(human, judge) > 0.9
    # Fewer than 40 items MUST never be marked trusted!
    small = compute_calibration(human, judge, within_1_threshold=0.8)
    assert small.within_1 == 1.0
    assert small.trusted is False

    # >= 40 items, within-1 >= 0.80, kappa >= 0.40 -> trusted!
    big_h = human * 8
    big_j = judge * 8
    big = compute_calibration(big_h, big_j, within_1_threshold=0.8, kappa_threshold=0.4, min_items=40)
    assert big.count == 40
    assert big.within_1 == 1.0
    assert big.cohens_kappa >= 0.4
    assert big.trusted is True

    # Low kappa fails even with >= 40 items and within_1 == 1.0
    flat_h = [4] * 40
    flat_j = [3] * 40
    low_k = compute_calibration(flat_h, flat_j, within_1_threshold=0.8, kappa_threshold=0.4, min_items=40)
    assert low_k.within_1 == 1.0
    assert low_k.cohens_kappa < 0.4
    assert low_k.trusted is False


def test_calibration_flags_untrusted_judge() -> None:
    report = compute_calibration([5, 5, 5, 1, 1], [1, 1, 1, 5, 5], within_1_threshold=0.8)
    assert report.trusted is False
    assert report.spearman < 0


def test_regression_gate_blocks_faithfulness_drop() -> None:
    ok, reasons = check_regression(
        candidate={"faithfulness_avg": 4.4, "signal_honesty_avg": 4.5, "overall_score": 4.3, "pass_rate": 0.9},
        baseline={"faithfulness_avg": 4.5, "signal_honesty_avg": 4.5, "overall_score": 4.3, "pass_rate": 0.9},
        tolerance=0.1,
    )
    assert ok is False
    assert any("faithfulness_avg" in r for r in reasons)
