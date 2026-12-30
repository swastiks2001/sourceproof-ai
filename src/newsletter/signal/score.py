"""Deterministic 0-100 Signal Score calculator driven by `config/signal.yaml`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from newsletter.config import load_signal_config
from newsletter.signal.labels import assign_signal_label


@dataclass(frozen=True)
class SignalResult:
    """Deterministic Signal Score breakdown for a story/thread."""

    score: int
    label: str
    components: dict[str, int]
    rationale: str


def compute_signal_score(
    *,
    has_primary_source: bool,
    verified_artifacts: list[dict[str, Any]],
    distinct_sources: int,
    third_party_benchmark: bool,
    available_now: bool,
    hype_phrase_count: int = 0,
    rationale: str = "",
    signal_cfg: dict[str, Any] | None = None,
) -> SignalResult:
    """Compute a deterministic 0-100 Signal Score from config weights."""
    cfg = signal_cfg or load_signal_config()
    weights = cfg.get("weights", {})
    penalties = cfg.get("penalties", {})
    cap = int(cfg.get("corroboration_cap_sources", 4))

    w_primary = int(weights.get("primary_source_found", 25))
    w_artifact = int(weights.get("verifiable_artifact", 25))
    w_corrob = int(weights.get("independent_corroboration", 20))
    w_bench = int(weights.get("benchmark_rigor", 15))
    w_avail = int(weights.get("availability_now", 15))

    p_hype_max = int(penalties.get("hype_language_max", 15))
    p_rumor = int(penalties.get("single_source_rumor", 10))

    has_verified = any(bool(a.get("verified")) for a in verified_artifacts)
    kinds = {str(a.get("kind", "")) for a in verified_artifacts if a.get("verified")}

    c_primary = w_primary if has_primary_source else 0
    c_artifact = w_artifact if has_verified else 0
    corrob_ratio = min(max(distinct_sources, 0), cap) / max(cap, 1)
    c_corrob = round(w_corrob * corrob_ratio)
    c_bench = w_bench if third_party_benchmark else 0
    c_avail = w_avail if available_now else 0

    hype_pen = -min(max(hype_phrase_count, 0) * 3, p_hype_max)
    rumor_pen = -p_rumor if (distinct_sources <= 1 and not has_primary_source) else 0

    raw_total = c_primary + c_artifact + c_corrob + c_bench + c_avail + hype_pen + rumor_pen
    score = max(0, min(100, raw_total))

    label = assign_signal_label(
        has_primary_source=has_primary_source,
        has_verified_artifact=has_verified,
        artifact_kinds=kinds,
        available_now=available_now,
        distinct_sources=distinct_sources,
        labels_cfg=cfg.get("labels"),
    )

    components = {
        "primary_source": c_primary,
        "verifiable_artifact": c_artifact,
        "corroboration": c_corrob,
        "benchmark_rigor": c_bench,
        "availability_now": c_avail,
        "hype_penalty": hype_pen,
        "rumor_penalty": rumor_pen,
    }
    auto_rationale = rationale.strip() or (
        f"Score {score}/100 ({label}): primary={has_primary_source}, "
        f"verified_artifacts={len(kinds)}, sources={distinct_sources}."
    )
    return SignalResult(score=score, label=label, components=components, rationale=auto_rationale)
