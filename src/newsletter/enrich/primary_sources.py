"""Primary-source URL classification and outbound link discovery."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

GITHUB_REPO_RE = re.compile(r"^/([^/]+)/([^/]+?)(?:\.git)?(?:/|$)")
HF_REPO_RE = re.compile(r"^/(datasets/|spaces/)?([^/]+)/([^/]+)(?:/|$)")
ARXIV_RE = re.compile(r"/(?:abs|pdf)/(\d{4}\.\d{4,5}(?:v\d+)?)")


def _host(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def is_primary_source(url: str, primary_domains: list[str]) -> bool:
    """Return True if URL belongs to a configured primary-source domain."""
    host = _host(url)
    return any(host == d or host.endswith(f".{d}") for d in primary_domains)


def classify_artifact_kind(url: str) -> str | None:
    """Infer artifact kind (`paper|repo|model|dataset|docs|demo|pricing`) from URL."""
    parts = urlsplit(url)
    host = _host(url)
    path = parts.path.lower()

    if host == "arxiv.org" and ARXIV_RE.search(path):
        return "paper"
    if host == "github.com":
        m = GITHUB_REPO_RE.match(parts.path)
        if m and m.group(1).lower() not in {"topics", "search", "features", "about", "settings", "orgs", "pricing"}:
            return "repo"
    if host == "huggingface.co":
        m = HF_REPO_RE.match(parts.path)
        if m:
            prefix = (m.group(1) or "").lower()
            if prefix == "datasets/":
                return "dataset"
            if prefix == "spaces/":
                return "demo"
            if m.group(2).lower() not in {"blog", "docs", "models", "datasets", "spaces", "tasks", "papers"}:
                return "model"
    if "pricing" in path:
        return "pricing"
    if host.startswith("docs.") or "/docs" in path:
        return "docs"
    return None


def discover_primary_artifacts(
    article_url: str,
    outbound_links: list[str],
    primary_domains: list[str],
) -> list[tuple[str, str]]:
    """Return unique `(kind, url)` artifact pairs from article URL + outbound links."""
    candidates = [article_url, *outbound_links]
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for url in candidates:
        if url in seen:
            continue
        if not is_primary_source(url, primary_domains):
            continue
        kind = classify_artifact_kind(url)
        if kind:
            seen.add(url)
            found.append((kind, url))
    return found


def parse_github_repo(url: str) -> tuple[str, str] | None:
    """Extract `(owner, repo)` from a GitHub URL."""
    if _host(url) != "github.com":
        return None
    m = GITHUB_REPO_RE.match(urlsplit(url).path)
    if not m:
        return None
    owner, repo = m.group(1), m.group(2)
    if owner.lower() in {"topics", "search", "features", "about", "settings", "orgs", "pricing"}:
        return None
    return owner, repo


def parse_hf_model_id(url: str) -> str | None:
    """Extract `<org>/<model>` from a Hugging Face model URL."""
    if _host(url) != "huggingface.co":
        return None
    m = HF_REPO_RE.match(urlsplit(url).path)
    if not m or m.group(1):
        return None
    org, name = m.group(2), m.group(3)
    if org.lower() in {"blog", "docs", "models", "datasets", "spaces", "tasks", "papers"}:
        return None
    return f"{org}/{name}"
