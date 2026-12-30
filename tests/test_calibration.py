"""Unit tests for judge calibration and offline eval regression gating."""

from newsletter.evals.calibration import compute_calibration, spearman_correlation
from newsletter.evals.runner import check_regression


def test_spearman_and_calibration() -> None:
    human = [5, 4, 2, 5, 3]
    judge = [5, 4, 2, 4, 3]
    assert spearman_correlation(human, judge) > 0.9
    report = compute_calibration(human, judge, within_1_threshold=0.8)
    assert report.within_1 == 1.0
    assert report.trusted is True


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
