"""Hindsight Score (7d/30d objective adoption) and 'Loudest vs. actually adopted' ranking."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from newsletter.config import load_signal_config


@dataclass(frozen=True)
class HindsightResult:
    """Computed 0-100 Hindsight Score from objective adoption deltas."""

    thread_id: str
    horizon_days: int
    stars_delta: int
    downloads_delta: int
    followup_count: int
    hindsight_score: int


def compute_hindsight_score(
    *,
    thread_id: str,
    horizon_days: int,
    stars_delta: int,
    downloads_delta: int,
    followup_count: int,
    signal_cfg: dict[str, Any] | None = None,
) -> HindsightResult:
    """Compute a normalized 0-100 hindsight adoption score using `config/signal.yaml`."""
    h_cfg = (signal_cfg or load_signal_config()).get("hindsight", {})
    weights = h_cfg.get("weights", {})
    caps = h_cfg.get("normalization_caps", {})

    w_stars = float(weights.get("stars_delta", 0.40))
    w_dl = float(weights.get("downloads_delta", 0.35))
    w_fu = float(weights.get("followup_count", 0.25))

    c_stars = max(float(caps.get("stars_delta", 5000)), 1.0)
    c_dl = max(float(caps.get("downloads_delta", 100000)), 1.0)
    c_fu = max(float(caps.get("followup_count", 10)), 1.0)

    n_stars = min(max(stars_delta, 0) / c_stars, 1.0)
    n_dl = min(max(downloads_delta, 0) / c_dl, 1.0)
    n_fu = min(max(followup_count, 0) / c_fu, 1.0)

    score = round(100.0 * (w_stars * n_stars + w_dl * n_dl + w_fu * n_fu))
    return HindsightResult(
        thread_id=thread_id,
        horizon_days=horizon_days,
        stars_delta=stars_delta,
        downloads_delta=downloads_delta,
        followup_count=followup_count,
        hindsight_score=max(0, min(100, score)),
    )


def compare_loudest_vs_adopted(
    entries: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Identify over-hyped (high launch noise, low hindsight) and under-rated stories."""
    if not entries:
        return {"loudest_low_adoption": [], "quiet_high_adoption": []}
    ranked = sorted(
        entries,
        key=lambda e: float(e.get("launch_score", 0)) - float(e.get("hindsight_score", 0)),
        reverse=True,
    )
    return {
        "loudest_low_adoption": ranked[:3],
        "quiet_high_adoption": list(reversed(ranked[-3:])),
    }
