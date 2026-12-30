"""Unit tests for URL normalization and hashing."""

from datetime import datetime

from newsletter.ingest.normalize import RawArticle, normalize_url, url_hash


def test_normalize_url_strips_tracking_and_fragment() -> None:
    raw = "https://www.Example.com/blog/post/?utm_source=hn&utm_medium=social&id=42#top"
    assert normalize_url(raw) == "https://example.com/blog/post?id=42"


def test_normalize_url_query_order_is_canonical() -> None:
    a = "https://example.com/item?b=2&a=1"
    b = "https://example.com/item?a=1&b=2&fbclid=xyz"
    assert normalize_url(a) == normalize_url(b)
    assert url_hash(a) == url_hash(b)


def test_raw_article_normalizes_title_and_tz() -> None:
    article = RawArticle(
        url="https://www.arxiv.org/abs/2501.00001/?utm_campaign=x",
        title="  New   Paper\n  Title  ",
        source="arXiv cs.AI",
        published_at=datetime(2026, 12, 30, 10, 0),
    )
    assert article.url == "https://arxiv.org/abs/2501.00001"
    assert article.title == "New Paper Title"
    assert article.published_at is not None
    assert article.published_at.tzinfo is not None
