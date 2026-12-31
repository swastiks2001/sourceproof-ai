"""Content hygiene helpers: strip LLM markdown, escape HTML, enforce preheader/blurb lengths."""

from __future__ import annotations

import html
import re
from typing import Any

MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
MD_BOLD_RE = re.compile(r"\*\*(.*?)\*\*")
MD_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
MD_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
MD_CODE_RE = re.compile(r"`([^`]+)`")
TEMPLATE_TOKEN_RE = re.compile(r"(\{\{|\}\})")


def strip_markdown_plain(text: Any) -> str:
    """Convert LLM output to clean plain text with no `**`, `##`, `{{`, or `}}` artifacts."""
    s = str(text or "")
    s = TEMPLATE_TOKEN_RE.sub("", s)
    s = MD_LINK_RE.sub(r"\1", s)
    s = MD_HEADING_RE.sub("", s)
    s = MD_BOLD_RE.sub(r"\1", s)
    s = MD_ITALIC_RE.sub(r"\1", s)
    s = MD_CODE_RE.sub(r"\1", s)
    s = s.replace("**", "").replace("##", "")
    return " ".join(s.split())


def safe_html_text(text: Any) -> str:
    """Escape plain text cleanly for safe live-text HTML rendering."""
    return html.escape(strip_markdown_plain(text), quote=True)


def truncate_words(text: Any, max_words: int = 75) -> str:
    """Truncate overly long blurbs gracefully on a word boundary."""
    clean = strip_markdown_plain(text)
    words = clean.split()
    if len(words) <= max_words:
        return clean
    return " ".join(words[:max_words]).rstrip(".,;:") + "…"


def fit_preheader(text: str, *, min_chars: int = 80, max_chars: int = 120) -> str:
    """Normalize preheader copy into the 80–120 character inbox-preview sweet spot."""
    clean = strip_markdown_plain(text)
    if len(clean) > max_chars:
        cut = clean[: max_chars - 1].rsplit(" ", 1)[0].rstrip(".,;:")
        return cut + "…"
    if len(clean) < min_chars:
        pad = " Primary-source links, deterministic signal scores, and our open scorecard inside."
        clean = (clean + pad)[:max_chars].rstrip()
        if len(clean) > max_chars:
            clean = clean[:max_chars]
    return clean


ALLOWED_SEND_PLACEHOLDERS = ("{{MANAGE_URL}}", "{{UNSUB_URL}}", "{{FEEDBACK_URL}}")


def assert_no_raw_artifacts(output: str) -> None:
    """Raise ValueError if raw template or markdown tokens leak into visible rendered text."""
    # Ignore CSS blocks (minified @media rules legitimately end with `}}`).
    scrubbed = re.sub(r"<style\b[^>]*>.*?</style>", "", output, flags=re.IGNORECASE | re.DOTALL)
    scrubbed = re.sub(r"<!--.*?-->", "", scrubbed, flags=re.DOTALL)
    # Permit the 3 explicit send-time per-subscriber URL placeholders (replaced at delivery time).
    for ph in ALLOWED_SEND_PLACEHOLDERS:
        scrubbed = scrubbed.replace(ph, "")
    for token in ("{{", "}}", "**", "##"):
        if token in scrubbed:
            raise ValueError(f"Rendered email contains forbidden raw token: {token!r}")
