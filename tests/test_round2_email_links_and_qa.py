"""Round 2 Section E tests: zero-LLM re-render, receipt labels, repo row, links & served Astro check."""

from __future__ import annotations

import functools
import http.server
import re
import socketserver
import threading
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from newsletter.render.compile import find_forbidden_email_patterns
from newsletter.render.render import _receipt_label, format_repo_receipt_line, render_daily_issue
from newsletter.render.site import load_issue_for_render


def test_receipt_labels_cover_ai_domains_and_never_emit_source() -> None:
    assert _receipt_label("https://github.com/org/repo") == "GitHub"
    assert _receipt_label("https://arxiv.org/abs/2501.0001") == "arXiv"
    assert _receipt_label("https://huggingface.co/org/model") == "Hugging Face"
    assert _receipt_label("https://openai.com/news/foo") == "OpenAI"
    assert _receipt_label("https://blog.google/technology/ai/bar") == "Google AI"
    assert _receipt_label("https://ai.meta.com/blog/baz") == "Meta AI"
    assert _receipt_label("https://mistral.ai/news/x") == "Mistral"
    assert _receipt_label("https://blogs.nvidia.com/blog/y") == "NVIDIA"
    assert _receipt_label("https://example.org/post") == "example.org"


def test_format_repo_receipt_line_hides_missing_fields() -> None:
    full = format_repo_receipt_line(
        {
            "full_name": "vllm-project/vllm",
            "stars": 12400,
            "stars_delta_7d": 820,
            "license": "Apache-2.0",
            "language": "Python",
            "latest_release_tag": "v0.7.0",
        }
    )
    assert "GITHUB · vllm-project/vllm" in full
    assert "12.4k (+820 this week)" in full
    assert "Apache-2.0" in full
    assert "Python" in full
    assert "latest v0.7.0" in full

    minimal = format_repo_receipt_line({"full_name": "org/repo"})
    assert minimal == "GITHUB · org/repo"
    assert "★" not in minimal
    assert "None" not in minimal


def test_issue_001_rerenders_with_zero_llm_calls_and_meets_e_rules() -> None:
    issue = load_issue_for_render(Path("site"), "2026-12-31")
    html, txt = render_daily_issue(
        issue,
        asset_base_url="https://swastiks2001.github.io/sourceproof-ai",
    )
    assert len(html.encode("utf-8")) < 90 * 1024
    assert find_forbidden_email_patterns(html) == []
    assert 'alt="SourceProof AI"' in html
    assert 'alt="✓"' not in html
    assert "Welcome to issue No. 001" in html
    assert "View in browser" in html
    assert "/archive/2026-12-31/#story-" in html
    assert "/scorecards/" not in html
    assert "/preferences.html" not in html
    assert "/unsubscribe.html" not in html
    assert "/feedback.html" not in html
    assert "/threads/" not in html
    assert "Thread timeline" not in html
    assert "{{MANAGE_URL}}" in html
    assert "{{UNSUB_URL}}" in html
    assert "{{FEEDBACK_URL}}" in html
    assert "GitHub: firecrawl/firecrawl" not in html
    assert "QUICK HITS" in html
    assert html.count("Try it in 5 min") <= 1
    assert "View in browser:" in txt
    assert "{{UNSUB_URL}}" in txt


def test_every_internal_email_link_resolves_against_built_astro_site() -> None:
    dist_dir = Path("site/dist")
    if not dist_dir.exists():
        import pytest

        pytest.skip("site/dist not built yet; run `npm run build` inside site/.")

    issue = load_issue_for_render(Path("site"), "2026-12-31")
    site_origin = "https://swastiks2001.github.io/sourceproof-ai"
    html, _ = render_daily_issue(issue, asset_base_url=site_origin)
    rendered = (
        html.replace("{{MANAGE_URL}}", f"{site_origin}/preferences/?t=test-token")
        .replace("{{UNSUB_URL}}", f"{site_origin}/unsubscribe/?t=test-token")
        .replace("{{FEEDBACK_URL}}", f"{site_origin}/feedback/?issue=2026-12-31&t=test-token")
    )

    # Serve site/dist under /sourceproof-ai prefix by creating a lightweight handler.
    base_handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(dist_dir))

    class _PrefixedHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            super().__init__(*args, directory=str(dist_dir), **kwargs)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/sourceproof-ai"):
                self.path = self.path[len("/sourceproof-ai") :] or "/"
            super().do_GET()

        def log_message(self, _fmt: str, *_args: object) -> None:
            return

    _ = base_handler
    with socketserver.TCPServer(("127.0.0.1", 0), _PrefixedHandler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            hrefs = re.findall(r'href="([^"]+)"', rendered)
            internal = [
                h.replace("&amp;", "&")
                for h in hrefs
                if h.startswith(site_origin)
            ]
            assert len(internal) >= 8
            with httpx.Client(timeout=5.0) as client:
                for url in sorted(set(internal)):
                    parsed = urlsplit(url)
                    local_url = f"http://127.0.0.1:{port}{parsed.path}"
                    if parsed.query:
                        local_url += f"?{parsed.query}"
                    resp = client.get(local_url)
                    assert resp.status_code < 400, f"Broken internal email link: {url} -> {resp.status_code}"
        finally:
            httpd.shutdown()
