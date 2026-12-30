"""Unit tests for RSS, Hacker News, arXiv parsers and source health."""

from datetime import UTC, datetime

from newsletter.ingest.arxiv import parse_arxiv_xml
from newsletter.ingest.hackernews import parse_hn_hits
from newsletter.ingest.rss import parse_feed_xml
from newsletter.ingest.source_health import SourceHealthState

RSS_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test AI Blog</title>
  <item>
    <title>Fresh Release</title>
    <link>https://example.com/fresh?utm_source=rss</link>
    <pubDate>Wed, 30 Dec 2026 04:00:00 GMT</pubDate>
    <description>Concrete benchmark results.</description>
  </item>
  <item>
    <title>Old Release</title>
    <link>https://example.com/old</link>
    <pubDate>Mon, 21 Dec 2026 04:00:00 GMT</pubDate>
    <description>Too old.</description>
  </item>
</channel></rss>
"""

ARXIV_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>https://arxiv.org/abs/2612.12345v1</id>
    <title>Efficient Sparse Attention</title>
    <summary>We propose a sparse attention kernel.</summary>
    <published>2026-12-30T02:00:00Z</published>
    <author><name>Ada Lovelace</name></author>
    <author><name>Alan Turing</name></author>
  </entry>
</feed>
"""


def test_parse_feed_xml_filters_old_items() -> None:
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    items = parse_feed_xml(RSS_FIXTURE, "Test AI Blog", lookback_hours=36, now=now)
    assert len(items) == 1
    assert items[0].title == "Fresh Release"
    assert items[0].url == "https://example.com/fresh"


def test_parse_arxiv_xml() -> None:
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    items = parse_arxiv_xml(ARXIV_FIXTURE, "cs.CL", lookback_hours=36, now=now)
    assert len(items) == 1
    assert items[0].source == "arXiv cs.CL"
    assert items[0].author == "Ada Lovelace, Alan Turing"


def test_parse_hn_hits_respects_min_points() -> None:
    payload = {
        "hits": [
            {"objectID": "1", "title": "Big AI launch", "url": "https://a.com", "points": 250, "num_comments": 40, "created_at_i": 1798600000},
            {"objectID": "2", "title": "Low score", "url": "https://b.com", "points": 25, "num_comments": 2, "created_at_i": 1798600000},
        ]
    }
    items = parse_hn_hits(payload, min_points=100)
    assert len(items) == 1
    assert items[0].title == "Big AI launch"


def test_source_health_transitions() -> None:
    state = SourceHealthState("Feed A")
    assert state.record_failure("timeout") == "healthy"
    assert state.record_failure("timeout") == "healthy"
    assert state.record_failure("timeout") == "degraded"
    for _ in range(4):
        status = state.record_failure("500")
    assert status == "disabled"
    assert state.record_success() == "healthy"
