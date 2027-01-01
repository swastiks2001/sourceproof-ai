"""Deterministic 0-100 Signal Score calculator driven by `config/signal.yaml`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from newsletter.config import load_signal_config
from newsletter.signal.labels import assign_signal_label

_LAB_HOSTS = (
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "blog.google",
    "ai.google.dev",
    "research.google",
    "ai.meta.com",
    "microsoft.com",
    "blogs.microsoft.com",
    "mistral.ai",
    "nvidia.com",
    "blogs.nvidia.com",
    "huggingface.co",
)
_NEWS_SOURCES = ("techcrunch", "the verge", "mit technology review", "venturebeat")


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def classify_source_type(source: str, url: str = "") -> str:
    """Classify an article into a balanced source bucket: lab|research|news|hn|release|repo|model."""
    s = (source or "").lower()
    parsed = urlsplit(url)
    host = parsed.netloc.lower().removeprefix("www.")
    if "github releases" in s or ("/releases" in parsed.path.lower() and _host_matches(host, "github.com")):
        return "release"
    if "github trending" in s or (_host_matches(host, "github.com") and "/releases" not in parsed.path.lower()):
        return "repo"
    if "hugging face trending" in s:
        return "model"
    if "arxiv" in s or _host_matches(host, "arxiv.org"):
        return "research"
    if "hacker news" in s:
        return "hn"
    if "hugging face blog" in s or any(_host_matches(host, d) for d in _LAB_HOSTS):
        return "lab"
    if any(ns in s for ns in _NEWS_SOURCES):
        return "news"
    return "news"


def compute_impact_score(
    *,
    source: str,
    url: str,
    distinct_sources: int = 1,
    stars_delta: int = 0,
    hf_likes: int = 0,
    published_at: datetime | str | None = None,
    lookback_hours: int = 36,
    now: datetime | None = None,
    signal_cfg: dict[str, Any] | None = None,
) -> int:
    """Compute a 0-100 Impact Score (news significance & momentum), separate from Signal Score."""
    cfg = signal_cfg or load_signal_config()
    icfg = cfg.get("impact", {})
    weights = icfg.get("weights", {})
    w_auth = int(weights.get("source_authority", 35))
    w_corrob = int(weights.get("corroboration", 25))
    w_vel = int(weights.get("velocity", 25))
    w_rec = int(weights.get("recency", 15))
    auth_map = icfg.get("source_authority_scores", {})

    stype = classify_source_type(source, url)
    auth_ratio = float(auth_map.get(stype, 0.7))
    c_auth = round(w_auth * max(0.0, min(1.0, auth_ratio)))

    corrob_cap = max(1, int(icfg.get("corroboration_cap_sources", 4)))
    c_corrob = round(w_corrob * (min(max(distinct_sources, 0), corrob_cap) / corrob_cap))

    star_cap = max(1, int(icfg.get("velocity_star_delta_cap", 500)))
    hf_cap = max(1, int(icfg.get("velocity_hf_likes_cap", 200)))
    vel_ratio = max(
        min(max(stars_delta, 0), star_cap) / star_cap,
        min(max(hf_likes, 0), hf_cap) / hf_cap,
    )
    c_vel = round(w_vel * vel_ratio)

    rec_ratio = 0.5
    if published_at is not None:
        dt: datetime | None = None
        if isinstance(published_at, datetime):
            dt = published_at if published_at.tzinfo else published_at.replace(tzinfo=UTC)
        else:
            try:
                parsed = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
                dt = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
            except ValueError:
                dt = None
        if dt is not None:
            age_hours = max(0.0, ((now or datetime.now(UTC)) - dt).total_seconds() / 3600.0)
            rec_ratio = max(0.0, 1.0 - (age_hours / max(float(lookback_hours), 1.0)))
    c_rec = round(w_rec * rec_ratio)

    return max(0, min(100, c_auth + c_corrob + c_vel + c_rec))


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
