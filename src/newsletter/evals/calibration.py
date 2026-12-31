"""Judge calibration against `evals/datasets/human_labels.jsonl`."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CalibrationReport:
    """Agreement metrics between LLM judge scores and human labels."""

    count: int
    exact_match: float
    within_1: float
    spearman: float
    cohens_kappa: float
    trusted: bool


def cohens_kappa(human_scores: list[float], judge_scores: list[float]) -> float:
    """Compute unweighted Cohen's kappa on rounded 1-5 discrete rubric scores."""
    n = min(len(human_scores), len(judge_scores))
    if n == 0:
        return 0.0
    hs = [round(v) for v in human_scores[:n]]
    js = [round(v) for v in judge_scores[:n]]
    p_o = sum(1 for a, b in zip(hs, js, strict=True) if a == b) / n
    labels = set(hs) | set(js)
    p_e = sum((hs.count(lbl) / n) * (js.count(lbl) / n) for lbl in labels)
    if p_e >= 1.0:
        return 1.0 if p_o >= 1.0 else 0.0
    return round((p_o - p_e) / (1.0 - p_e), 4)


def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def spearman_correlation(x: list[float], y: list[float]) -> float:
    """Compute Spearman rank correlation without external dependencies."""
    if len(x) != len(y) or len(x) < 2:
        return 0.0
    rx = _ranks(x)
    ry = _ranks(y)
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    den_x = math.sqrt(sum((a - mx) ** 2 for a in rx))
    den_y = math.sqrt(sum((b - my) ** 2 for b in ry))
    if den_x == 0.0 or den_y == 0.0:
        return 0.0
    return round(num / (den_x * den_y), 4)


def compute_calibration(
    human_scores: list[float],
    judge_scores: list[float],
    *,
    within_1_threshold: float = 0.80,
    kappa_threshold: float = 0.40,
    min_items: int = 40,
) -> CalibrationReport:
    """Compute exact match, within-1, Spearman, and Cohen's kappa.

    Trusted ONLY when n >= min_items (40), within_1 >= 0.80, AND kappa >= 0.40.
    """
    n = min(len(human_scores), len(judge_scores))
    if n == 0:
        return CalibrationReport(
            count=0, exact_match=0.0, within_1=0.0, spearman=0.0, cohens_kappa=0.0, trusted=False
        )
    hs = human_scores[:n]
    js = judge_scores[:n]
    exact = sum(1 for a, b in zip(hs, js, strict=True) if round(a) == round(b)) / n
    within1 = sum(1 for a, b in zip(hs, js, strict=True) if abs(a - b) <= 1.0) / n
    rho = spearman_correlation(hs, js)
    kappa = cohens_kappa(hs, js)
    trusted = (n >= min_items) and (within1 >= within_1_threshold) and (kappa >= kappa_threshold)
    return CalibrationReport(
        count=n,
        exact_match=round(exact, 4),
        within_1=round(within1, 4),
        spearman=rho,
        cohens_kappa=kappa,
        trusted=trusted,
    )


def load_human_labels(path: Path) -> list[dict[str, object]]:
    """Load JSONL human-labeled calibration items."""
    rows: list[dict[str, object]] = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows
