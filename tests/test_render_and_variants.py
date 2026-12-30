"""Unit tests for persona variants, stack-tag boosting, and HTML/text rendering."""

from newsletter.deliver.variants import (
    boost_order_by_stack_tags,
    build_all_persona_variants,
    build_persona_variant,
)
from newsletter.render.render import estimate_reading_minutes, render_daily_issue


def _sample_issue() -> dict:
    return {
        "issue_date": "2026-12-30",
        "subject": "Verified open-weights release and sparse attention benchmarks",
        "intro": "Today brought one verified open-weights release and one reproducible paper.",
        "tldr": [
            "Open-weights Model A shipped with Apache-2.0 repo and Hugging Face weights.",
            "Sparse attention paper reports lower memory use on long contexts.",
            "Policy brief updates EU compliance timelines.",
        ],
        "read_one_title": "Model A Open Release",
        "read_one_reason": "It ships verifiable weights, eval scripts, and an Apache-2.0 repo today.",
        "items": [
            {
                "article_id": "1",
                "thread_id": "t-1",
                "title": "Model A Open Release",
                "url": "https://github.com/example/model-a",
                "category": "Open Source",
                "signal_score": 88,
                "signal_label": "Shipped & verifiable",
                "blurb": "Model A shipped open weights and evaluation scripts under Apache-2.0. Independent tests match the published latency range.",
                "lenses": {
                    "engineer": "Drop-in OpenAI-compatible serving via vLLM lowers self-hosting setup.",
                    "researcher": "Full training recipe and ablations are published for replication.",
                    "product": "Apache-2.0 licensing removes vendor lock-in for commercial products.",
                    "leader": "Reduces API cost risk and simplifies on-prem compliance reviews.",
                    "student": "Great small model to inspect fine-tuning scripts end to end.",
                },
                "receipt_urls": ["https://github.com/example/model-a"],
                "try_it": "Try it in 5 minutes: clone the repo and run quickstart.py.",
                "embedding": [1.0, 0.0],
            },
            {
                "article_id": "2",
                "thread_id": "t-2",
                "title": "Sparse Attention Kernel Paper",
                "url": "https://arxiv.org/abs/2612.12345",
                "category": "Research",
                "signal_score": 74,
                "signal_label": "Research result",
                "blurb": "Researchers published a sparse attention kernel cutting memory overhead on 64k-token prompts.",
                "lenses": {
                    "engineer": "Watch for CUDA kernel packaging before adopting in production.",
                    "researcher": "Useful baseline for long-context efficiency studies.",
                },
                "receipt_urls": ["https://arxiv.org/abs/2612.12345"],
                "try_it": None,
                "embedding": [0.0, 1.0],
            },
        ],
    }


def test_build_persona_variants_and_stack_boost() -> None:
    issue = _sample_issue()
    eng = build_persona_variant(issue, "engineer", persona_label="Engineer")
    res = build_persona_variant(issue, "researcher", persona_label="Researcher")
    assert eng["items"][0]["lens_line"] != res["items"][0]["lens_line"]

    all_variants = build_all_persona_variants(issue)
    assert "engineer" in all_variants
    assert "researcher" in all_variants
    assert "default" in all_variants

    reordered = boost_order_by_stack_tags(issue["items"], [0.0, 1.0])
    assert reordered[0]["article_id"] == "2"


def test_render_daily_issue_html_and_text() -> None:
    issue = build_persona_variant(_sample_issue(), "engineer", persona_label="Engineer")
    html, text = render_daily_issue(issue, inline_css=True)
    assert "Model A Open Release" in html
    assert "Signal 88" in html
    assert "RECEIPTS:" in html
    assert "SCORECARD" in html
    assert "style=" in html
    assert "Model A Open Release" in text
    assert estimate_reading_minutes(issue) >= 1
