"""Rubric thresholds and fixed failure taxonomy for Gate 1 and Gate 2."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from newsletter.config import load_thresholds_config

FAILURE_TAGS: tuple[str, ...] = (
    "hallucination",
    "overstated_signal",
    "missing_why",
    "too_long",
    "jargon",
    "stale",
    "duplicate",
    "not_novel",
    "weak_subject",
    "off_topic",
    "bad_context",
    "generic_lens",
)


@dataclass(frozen=True)
class EvalThresholds:
    """Numeric quality gate thresholds loaded from `config/thresholds.yaml`."""

    faithfulness_min: float = 4.0
    signal_honesty_min: float = 4.0
    newsworthiness_min: float = 3.0
    default_metric_min: float = 3.0
    issue_overall_min: float = 3.5
    regression_tolerance: float = 0.1
    judge_calibration_within_1_min: float = 0.80
    judge_calibration_kappa_min: float = 0.40
    judge_calibration_min_items: int = 40


def load_eval_thresholds(thresholds_cfg: dict[str, Any] | None = None) -> EvalThresholds:
    """Load EvalThresholds from config."""
    cfg = (thresholds_cfg or load_thresholds_config()).get("eval_thresholds", {})
    return EvalThresholds(
        faithfulness_min=float(cfg.get("faithfulness_min", 4.0)),
        signal_honesty_min=float(cfg.get("signal_honesty_min", 4.0)),
        newsworthiness_min=float(cfg.get("newsworthiness_min", 3.0)),
        default_metric_min=float(cfg.get("default_metric_min", 3.0)),
        issue_overall_min=float(cfg.get("issue_overall_min", 3.5)),
        regression_tolerance=float(cfg.get("regression_tolerance", 0.1)),
        judge_calibration_within_1_min=float(cfg.get("judge_calibration_within_1_min", 0.80)),
        judge_calibration_kappa_min=float(cfg.get("judge_calibration_kappa_min", 0.40)),
        judge_calibration_min_items=int(cfg.get("judge_calibration_min_items", 40)),
    )
