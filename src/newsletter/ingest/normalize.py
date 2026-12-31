"""URL normalization, hashing, and canonical RawArticle model."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "ref",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
}


def normalize_url(url: str) -> str:
    """Strip tracking query parameters, fragments, and redundant trailing slashes."""
    raw = url.strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    scheme = parts.scheme.lower() or "https"
    netloc = parts.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parts.path.rstrip("/") or "/"
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    query_pairs.sort()
    query = urlencode(query_pairs)
    return urlunsplit((scheme, netloc, path, query, ""))


def url_hash(url: str) -> str:
    """Return SHA-256 hex digest of the normalized URL."""
    canonical = normalize_url(url)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class RawArticle:
    """Canonical article payload produced by all ingestion adapters."""

    url: str
    title: str
    source: str
    author: str | None = None
    published_at: datetime | None = None
    summary_raw: str = ""
    content: str = ""
    outbound_links: list[str] = field(default_factory=list)
    url_hash: str = ""

    def __post_init__(self) -> None:
        self.url = normalize_url(self.url)
        self.url_hash = url_hash(self.url)
        self.title = " ".join(self.title.split())
        if self.published_at is None:
            self.published_at = datetime.now(UTC)
        elif self.published_at.tzinfo is None:
            self.published_at = self.published_at.replace(tzinfo=UTC)
