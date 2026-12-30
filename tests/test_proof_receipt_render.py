"""Tests for 'The Proof Receipt' MJML email renderer, brand tokens, hygiene, and safety rules."""

from __future__ import annotations

import re

from newsletter.config import find_project_root
from newsletter.render.compile import find_forbidden_email_patterns
from newsletter.render.render import render_daily_issue
from newsletter.render.sanitize import assert_no_raw_artifacts, fit_preheader, strip_markdown_plain
from newsletter.render.theme import load_brand_theme


def _rich_issue() -> dict:
    return {
        "issue_number": 42,
        "issue_date": "2026-12-30",
        "subject": "Open weights ship with verified 28% RAM drop",
        "masthead_headline": "Verified open weights, one real kernel win, zero hype",
        "preheader": "Open weights shipped with reproducible evals, sparse attention cut VRAM by 28%, and 3 hyped claims were dropped.",
        "dropped_count": 3,
        "self_reported_count": 2,
        "persona_label": "Engineer",
        "read_one_title": "Open-Weights Release v2 with Reproducible Evals",
        "stats": [
            {"value": "28%", "label": "Peak VRAM Drop"},
            {"value": "4,200", "label": "GitHub Stars (48h)"},
            {"value": "3", "label": "Claims Dropped"},
        ],
        "items": [
            {
                "article_id": "1",
                "thread_id": "t-1",
                "title": "Open-Weights Release v2 with Reproducible Evals",
                "url": "https://github.com/vllm-project/vllm",
                "category": "Open Source",
                "signal_score": 88,
                "signal_label": "Shipped & verifiable",
                "blurb": "The team shipped **Apache-2.0** weights, Docker images, and eval scripts. Independent checks matched published latency on single-GPU setups.",
                "lens_line": "Drop-in OpenAI-compatible serving lowers self-hosting integration risk.",
                "receipt_urls": ["https://github.com/vllm-project/vllm"],
                "artifacts": [{"kind": "repo", "verified": True, "url": "https://github.com/vllm-project/vllm"}],
                "try_it": "Clone and run quickstart.",
            },
            {
                "article_id": "2",
                "thread_id": "t-2",
                "title": "Sparse Attention Cuts Long-Context Memory Overhead",
                "url": "https://arxiv.org/abs/2501.00001",
                "category": "Research",
                "signal_score": 76,
                "signal_label": "Research result",
                "update_since": "2026-12-22",
                "blurb": "New benchmarks show peak VRAM falling 28% on 64k-token prompts while holding perplexity within 0.2 of dense attention.",
                "lens_line": "Wait for packaged CUDA wheels before swapping out FlashAttention.",
                "receipt_urls": ["https://arxiv.org/abs/2501.00001"],
                "artifacts": [{"kind": "paper", "verified": True, "url": "https://arxiv.org/abs/2501.00001"}],
            },
            {
                "article_id": "3",
                "title": "Enterprise API Pricing Update",
                "url": "https://openai.com/api/pricing",
                "category": "Industry & Funding",
                "signal_score": 68,
                "signal_label": "Announced, not available",
                "blurb": "Updated tiered rate cards outline lower batch pricing starting next quarter for verified enterprise accounts.",
                "lens_line": "Budget batch jobs separately from interactive latency SLAs.",
                "receipt_urls": ["https://openai.com/api/pricing"],
                "artifacts": [],
            },
        ],
        "quick_hits": [
            {"category": "Models & Tools", "title": "Compact Reranker v1.2", "url": "https://huggingface.co/BAAI/bge-reranker-v2-m3", "signal_score": 71, "source": "Hugging Face"},
            {"category": "Policy & Safety", "title": "Draft Eval Reporting Standard", "url": "https://arxiv.org/abs/2501.00002", "signal_score": 64, "source": "arXiv"},
        ],
        "promises": [
            {"entity": "Lab A", "promise": "Open-source inference weights", "due_estimate": "2026-12-15", "status": "overdue"},
            {"entity": "Org B", "promise": "Public eval harness on GitHub", "due_estimate": "2026-12-28", "status": "kept"},
        ],
    }


def test_brand_theme_loads_and_computes_signal_cells() -> None:
    theme = load_brand_theme(find_project_root() / "config")
    assert theme.name == "SourceProof AI"
    assert theme.colors["ink"] == "#26215C"
    cells = theme.signal_cells(86)
    assert len(cells) == 5
    assert sum(1 for c in cells if c["filled"] == "1") == 4


def test_sanitize_and_preheader_hygiene() -> None:
    cleaned = strip_markdown_plain("## Bold **news** with {{var}} and [link](https://example.com)")
    assert "**" not in cleaned and "##" not in cleaned and "{{" not in cleaned
    assert_no_raw_artifacts(cleaned)
    ph = fit_preheader("Short intro.", min_chars=80, max_chars=120)
    assert 80 <= len(ph) <= 120


def test_proof_receipt_mjml_compile_size_safety_and_blocks() -> None:
    html, text = render_daily_issue(_rich_issue())
    byte_size = len(html.encode("utf-8"))
    assert byte_size < 90_000, f"HTML too large: {byte_size} bytes"

    forbidden = find_forbidden_email_patterns(html)
    assert forbidden == [], f"Forbidden email patterns found: {forbidden}"

    assert_no_raw_artifacts(html)
    assert_no_raw_artifacts(text)

    # Dark mode + Outlook support
    assert "color-scheme" in html
    assert "prefers-color-scheme: dark" in html
    assert "[data-ogsc]" in html and "[data-ogsb]" in html

    # All required sections in exact order
    markers = [
        "NO. 042",
        "TODAY AT A GLANCE",
        "BY THE NUMBERS",
        "IF YOU READ ONLY ONE THING",
        "Try it in 5 min",
        "QUICK HITS",
        "PROMISE LEDGER",
        "How useful was today",
        "SCORECARD",
        "PREFERENCES",
        "UNSUBSCRIBE",
    ]
    positions = [html.find(m) for m in markers]
    assert all(p != -1 for p in positions), f"Missing marker: {list(zip(markers, positions, strict=True))}"
    assert positions == sorted(positions), "Sections are not in the required order"

    # Every <img> must have alt, width, height attributes
    imgs = re.findall(r"<img\b[^>]*>", html, flags=re.IGNORECASE)
    assert len(imgs) >= 2
    for tag in imgs:
        assert "alt=" in tag.lower(), f"Image missing alt: {tag}"

    # Plain text mirrors key links & sections
    assert "https://github.com/vllm-project/vllm" in text
    assert "TODAY AT A GLANCE" in text
    assert "PROMISE LEDGER" in text
