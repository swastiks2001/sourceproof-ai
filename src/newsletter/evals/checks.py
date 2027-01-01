"""Gate 1 — deterministic quality checks (no LLM, cannot be gamed)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from newsletter.config import load_signal_config, load_thresholds_config
from newsletter.enrich.primary_sources import is_primary_source
from newsletter.rag.embeddings import cosine_similarity

NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?%?")
TEMPLATE_VAR_RE = re.compile(r"(\{\{.*?\}\}|\{[a-zA-Z_][a-zA-Z0-9_]*\})")


@dataclass
class CheckResult:
    """Outcome of a single Gate 1 check."""

    check_name: str
    passed: bool
    reason: str = ""
    article_id: str | None = None


@dataclass
class Gate1Report:
    """Aggregate Gate 1 result across all items and issue-level constraints."""

    checks: list[CheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def failed_checks(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.passed]

    def failed_article_ids(self) -> set[str]:
        return {c.article_id for c in self.failed_checks if c.article_id}


def _extract_numbers(text: str) -> set[str]:
    return {m.group(0) for m in NUMBER_RE.finditer(text)}


def check_item_gate1(
    item: dict[str, Any],
    *,
    allowed_urls: set[str],
    primary_domains: list[str],
    banned_hype: list[str],
    blurb_min_words: int = 25,
    blurb_max_words: int = 90,
    lens_max_words: int = 25,
) -> list[CheckResult]:
    """Run all per-item deterministic Gate 1 checks."""
    article_id = str(item.get("article_id", item.get("id", "")))
    results: list[CheckResult] = []
    blurb = str(item.get("blurb", "")).strip()
    source_text = str(item.get("source_text", item.get("content", item.get("summary_raw", ""))))
    receipt_urls = [str(u) for u in item.get("receipt_urls", [])]
    artifacts = list(item.get("artifacts", []))
    has_verified_artifact = any(bool(a.get("verified")) for a in artifacts)

    # 1. Blurb word budget
    wc = len(blurb.split())
    results.append(
        CheckResult(
            check_name="blurb_length",
            passed=(blurb_min_words <= wc <= blurb_max_words),
            reason="" if blurb_min_words <= wc <= blurb_max_words else f"Blurb has {wc} words (expected {blurb_min_words}-{blurb_max_words}).",
            article_id=article_id,
        )
    )

    # 2. URLs exist in allowed input/enriched set
    item_url = str(item.get("url", ""))
    bad_urls = [u for u in [item_url, *receipt_urls] if u and allowed_urls and u not in allowed_urls]
    results.append(
        CheckResult(
            check_name="urls_allowed",
            passed=(len(bad_urls) == 0),
            reason="" if not bad_urls else f"Unknown/unverified URLs: {bad_urls}",
            article_id=article_id,
        )
    )

    # 3. Every Receipt must be a primary source
    non_primary = [u for u in receipt_urls if not is_primary_source(u, primary_domains)]
    results.append(
        CheckResult(
            check_name="receipts_primary",
            passed=(len(non_primary) == 0),
            reason="" if not non_primary else f"Non-primary receipt URLs: {non_primary}",
            article_id=article_id,
        )
    )

    # 4. Numbers in blurb must appear in source text (prevents invented stats)
    if source_text:
        blurb_nums = _extract_numbers(blurb)
        source_nums = _extract_numbers(source_text)
        # Allow small bare digits already common in prose only if present in source
        unmatched = sorted(n for n in blurb_nums if n not in source_nums)
        results.append(
            CheckResult(
                check_name="numbers_grounded",
                passed=(len(unmatched) == 0),
                reason="" if not unmatched else f"Numbers not found in source text: {unmatched}",
                article_id=article_id,
            )
        )

    # 5. Signal label consistency
    signal_label = str(item.get("signal_label", ""))
    label_ok = not (signal_label == "Shipped & verifiable" and not has_verified_artifact)
    results.append(
        CheckResult(
            check_name="signal_label_consistent",
            passed=label_ok,
            reason="" if label_ok else "'Shipped & verifiable' requires at least one verified artifact.",
            article_id=article_id,
        )
    )

    # 6. Try-it line allowed only with a verified artifact
    try_it = item.get("try_it")
    try_ok = (not try_it) or has_verified_artifact
    results.append(
        CheckResult(
            check_name="try_it_verified",
            passed=try_ok,
            reason="" if try_ok else "'Try it' line present without a verified artifact.",
            article_id=article_id,
        )
    )

    # 7. Novelty check for follow-up updates
    is_followup = bool(item.get("is_followup", False))
    is_novel = bool(item.get("is_novel", True))
    results.append(
        CheckResult(
            check_name="novelty_required",
            passed=(not is_followup or is_novel),
            reason="" if (not is_followup or is_novel) else "Repeated thread update lacks novelty.",
            article_id=article_id,
        )
    )

    # 8. Lens line word cap
    lenses = dict(item.get("lenses", {}))
    if item.get("lens_line"):
        lenses.setdefault("_default", str(item["lens_line"]))
    too_long_lenses = [k for k, v in lenses.items() if len(str(v).split()) > lens_max_words]
    results.append(
        CheckResult(
            check_name="lens_length",
            passed=(len(too_long_lenses) == 0),
            reason="" if not too_long_lenses else f"Lens lines exceed {lens_max_words} words: {too_long_lenses}",
            article_id=article_id,
        )
    )

    # 9. Banned hype phrases & leftover template variables
    combined = f"{item.get('title', '')} {blurb} {try_it or ''}".lower()
    hype_hits = [p for p in banned_hype if p.lower() in combined]
    results.append(
        CheckResult(
            check_name="no_banned_hype",
            passed=(len(hype_hits) == 0),
            reason="" if not hype_hits else f"Banned hype phrases found: {hype_hits}",
            article_id=article_id,
        )
    )
    has_leftover_var = bool(TEMPLATE_VAR_RE.search(f"{item.get('title', '')} {blurb}"))
    results.append(
        CheckResult(
            check_name="no_template_vars",
            passed=(not has_leftover_var),
            reason="" if not has_leftover_var else "Leftover template variable detected.",
            article_id=article_id,
        )
    )
    title_raw = str(item.get("title", "")).strip()
    bad_repo_title = bool(re.match(r"^github:\s*[^/\s]+/[^/\s]+$", title_raw, re.IGNORECASE))
    results.append(
        CheckResult(
            check_name="news_headline",
            passed=(not bad_repo_title),
            reason="" if not bad_repo_title else f"Headline must be news-style, not '{title_raw}'.",
            article_id=article_id,
        )
    )
    return results


def run_gate1(
    issue: dict[str, Any],
    *,
    allowed_urls: set[str] | None = None,
    thresholds_cfg: dict[str, Any] | None = None,
    signal_cfg: dict[str, Any] | None = None,
    dup_threshold: float = 0.85,
) -> Gate1Report:
    """Run full Gate 1 deterministic checks over items and issue metadata."""
    t_cfg = thresholds_cfg or load_thresholds_config()
    s_cfg = signal_cfg or load_signal_config()
    pipe = t_cfg.get("pipeline", {})
    banned_hype = list(t_cfg.get("banned_hype_phrases", []))
    primary_domains = list(s_cfg.get("primary_domains", []))

    items = list(issue.get("items", []))
    url_pool = allowed_urls if allowed_urls is not None else {
        str(u)
        for it in items
        for u in [it.get("url", ""), *it.get("receipt_urls", [])]
        if u
    }

    report = Gate1Report()
    for item in items:
        report.checks.extend(
            check_item_gate1(
                item,
                allowed_urls=url_pool,
                primary_domains=primary_domains,
                banned_hype=banned_hype,
                blurb_min_words=int(pipe.get("blurb_min_words", 25)),
                blurb_max_words=int(pipe.get("blurb_max_words", 90)),
                lens_max_words=int(pipe.get("lens_max_words", 25)),
            )
        )

    # Subject length
    subject = str(issue.get("subject", ""))
    max_subj = int(pipe.get("subject_max_chars", 70))
    report.checks.append(
        CheckResult(
            check_name="subject_length",
            passed=(0 < len(subject) <= max_subj),
            reason="" if (0 < len(subject) <= max_subj) else f"Subject length {len(subject)} (expected 1-{max_subj}).",
        )
    )

    # Reading budget
    max_words = int(pipe.get("max_reading_words", 1000))
    total_words = len(str(issue.get("intro", "")).split()) + sum(
        len(str(it.get("blurb", "")).split()) for it in items
    )
    report.checks.append(
        CheckResult(
            check_name="reading_budget",
            passed=(total_words <= max_words),
            reason="" if total_words <= max_words else f"Issue has {total_words} words (budget {max_words}).",
        )
    )

    # Min items and category diversity
    min_items = int(pipe.get("min_items", 5))
    report.checks.append(
        CheckResult(
            check_name="min_items",
            passed=(len(items) >= min_items),
            reason="" if len(items) >= min_items else f"Only {len(items)} items (minimum {min_items}).",
        )
    )
    min_cats = int(pipe.get("min_categories", 3))
    cats = {str(it.get("category", "")) for it in items if it.get("category")}
    report.checks.append(
        CheckResult(
            check_name="category_diversity",
            passed=(len(cats) >= min_cats),
            reason="" if len(cats) >= min_cats else f"Only {len(cats)} categories (minimum {min_cats}).",
        )
    )

    # Near-duplicate embeddings check
    dup_found = False
    for i in range(len(items)):
        emb_i = items[i].get("embedding")
        if not emb_i:
            continue
        for j in range(i + 1, len(items)):
            emb_j = items[j].get("embedding")
            if emb_j and cosine_similarity(emb_i, emb_j) >= dup_threshold:
                dup_found = True
                break
    report.checks.append(
        CheckResult(
            check_name="no_near_duplicates",
            passed=(not dup_found),
            reason="" if not dup_found else "Near-duplicate items detected (cosine >= 0.85).",
        )
    )
    return report
