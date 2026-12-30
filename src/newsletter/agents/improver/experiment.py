"""Baseline vs. candidate acceptance gate for improvement proposals."""

from __future__ import annotations

from typing import Any

from newsletter.evals.runner import check_regression


def should_accept_proposal(
    *,
    target_metric: str,
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    tolerance: float = 0.1,
) -> tuple[bool, list[str]]:
    """Accept only if target metric strictly improves and nothing regresses illegally."""
    reasons: list[str] = []
    base_target = float(baseline.get(target_metric, 0.0))
    cand_target = float(candidate.get(target_metric, 0.0))
    if cand_target <= base_target:
        reasons.append(f"Target metric '{target_metric}' did not improve ({cand_target} <= {base_target}).")

    ok_reg, reg_reasons = check_regression(candidate, baseline, tolerance=tolerance)
    if not ok_reg:
        reasons.extend(reg_reasons)

    return (len(reasons) == 0), reasons
