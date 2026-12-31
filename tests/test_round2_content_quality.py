"""Tests for Round 2 Section A: content quality, momentum, diversity, impact score & leniency flag."""

from datetime import UTC, datetime, timedelta

from newsletter.enrich.github import fetch_recent_repo_releases, fetch_trending_ai_repos
from newsletter.evals.checks import check_item_gate1
from newsletter.evals.heal import HealOutcome
from newsletter.evals.judge import item_passed_judge
from newsletter.evals.scorecard import build_scorecard_data
from newsletter.ingest.normalize import RawArticle
from newsletter.llm.schemas import JudgeItemScore
from newsletter.pipeline import pre_filter_candidates, select_diverse_top_items
from newsletter.signal.score import compute_impact_score


class _FakeResp:
    def __init__(self, status_code: int, payload: object) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> object:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeClient:
    def __init__(self, mapping: dict[str, _FakeResp]) -> None:
        self.mapping = mapping

    def get(self, url: str, params: dict | None = None) -> _FakeResp:  # type: ignore[type-arg]
        for key, resp in self.mapping.items():
            if key in url:
                return resp
        return _FakeResp(404, {})


def test_raw_article_always_sets_published_at() -> None:
    art = RawArticle(url="https://example.com/a", title="Test", source="News")
    assert art.published_at is not None
    assert art.published_at.tzinfo is not None


def test_github_releases_and_star_delta_filtering() -> None:
    now = datetime.now(UTC)
    rel_client = _FakeClient(
        {
            "/releases/latest": _FakeResp(
                200,
                {
                    "tag_name": "v2.1.0",
                    "name": "v2.1.0 Fast Kernels",
                    "published_at": (now - timedelta(hours=6)).isoformat(),
                    "html_url": "https://github.com/org/repo/releases/tag/v2.1.0",
                    "body": "Speedups on H100.",
                },
            )
        }
    )
    rels = fetch_recent_repo_releases(["org/repo"], lookback_hours=48, user_agent="test", client=rel_client)  # type: ignore[arg-type]
    assert len(rels) == 1
    assert "v2.1.0" in rels[0].title
    assert rels[0].source == "GitHub Releases"

    trend_client = _FakeClient(
        {
            "/search/repositories": _FakeResp(
                200,
                {
                    "items": [
                        {
                            "html_url": "https://github.com/a/slow",
                            "full_name": "a/slow",
                            "stargazers_count": 500,
                            "created_at": now.isoformat(),
                            "description": "Slow repo",
                        },
                        {
                            "html_url": "https://github.com/b/fast",
                            "full_name": "b/fast",
                            "stargazers_count": 500,
                            "created_at": now.isoformat(),
                            "description": "Fast momentum repo",
                        },
                    ]
                },
            )
        }
    )
    repos = fetch_trending_ai_repos(
        ["llm"],
        min_star_delta=10,
        user_agent="test",
        snapshot_delta_fn=lambda name, _s: (1, 1) if name == "a/slow" else (40, 120),
        client=trend_client,  # type: ignore[arg-type]
    )
    assert len(repos) == 1
    assert "fast" in repos[0].url
    assert not repos[0].title.startswith("GitHub: ")


def test_diverse_selection_caps_repos_and_categories_and_includes_lab() -> None:
    now = datetime.now(UTC).isoformat()
    cands = [
        {"id": f"r{i}", "source": "GitHub Trending AI", "url": f"https://github.com/o/r{i}", "category": "Open Source", "impact_score": 90 - i}
        for i in range(5)
    ] + [
        {"id": "lab1", "source": "OpenAI News", "url": "https://openai.com/news/x", "category": "Big Stories", "impact_score": 40, "published_at": now},
        {"id": "n1", "source": "TechCrunch AI", "url": "https://techcrunch.com/1", "category": "Industry & Funding", "impact_score": 70},
        {"id": "n2", "source": "The Verge AI", "url": "https://theverge.com/2", "category": "Industry & Funding", "impact_score": 68},
        {"id": "n3", "source": "MIT Technology Review AI", "url": "https://technologyreview.com/3", "category": "Industry & Funding", "impact_score": 66},
        {"id": "n4", "source": "VentureBeat AI", "url": "https://venturebeat.com/4", "category": "Industry & Funding", "impact_score": 64},
        {"id": "p1", "source": "arXiv cs.AI", "url": "https://arxiv.org/abs/2501.0001", "category": "Research", "impact_score": 65},
    ]
    selected, backups = select_diverse_top_items(cands, max_items=7, per_category_cap=3, repo_model_cap=2)
    ids = {x["id"] for x in selected}
    assert "lab1" in ids
    assert sum(1 for x in selected if x["id"].startswith("r")) <= 2
    assert sum(1 for x in selected if x["category"] == "Industry & Funding") <= 3
    assert len(backups) > 0


def test_pre_filter_round_robins_sources() -> None:
    arts = [
        {"url": f"https://github.com/o/r{i}", "source": "GitHub Trending AI", "summary_raw": "x" * 200}
        for i in range(6)
    ] + [
        {"url": "https://deepmind.google/blog/x", "source": "Google AI / DeepMind Blog", "summary_raw": "short"},
        {"url": "https://arxiv.org/abs/2501.0002", "source": "arXiv cs.AI", "summary_raw": "short"},
    ]
    out = pre_filter_candidates(arts, ["github.com"], limit=4, max_repo_model=2)
    assert out[0]["source"] == "Google AI / DeepMind Blog"
    assert sum(1 for x in out if x["source"] == "GitHub Trending AI") <= 2


def test_impact_score_ranks_lab_above_bare_repo() -> None:
    now = datetime.now(UTC)
    lab = compute_impact_score(source="OpenAI News", url="https://openai.com/news/a", distinct_sources=3, published_at=now, now=now)
    repo = compute_impact_score(source="GitHub Trending AI", url="https://github.com/o/r", distinct_sources=1, stars_delta=0, published_at=now - timedelta(hours=30), now=now)
    assert lab > repo


def test_gate1_rejects_github_owner_repo_headline() -> None:
    checks = check_item_gate1(
        {
            "article_id": "1",
            "title": "GitHub: firecrawl/firecrawl",
            "url": "https://github.com/firecrawl/firecrawl",
            "blurb": " ".join(["word"] * 35),
            "receipt_urls": ["https://github.com/firecrawl/firecrawl"],
            "artifacts": [{"kind": "repo", "verified": True}],
            "signal_label": "Shipped & verifiable",
        },
        allowed_urls={"https://github.com/firecrawl/firecrawl"},
        primary_domains=["github.com"],
        banned_hype=[],
    )
    by_name = {c.check_name: c for c in checks}
    assert not by_name["news_headline"].passed


def test_newsworthiness_gate_and_suspicious_leniency_flag() -> None:
    low_news = JudgeItemScore(
        article_id="a1",
        faithfulness_reasoning="ok",
        faithfulness=5,
        signal_honesty_reasoning="ok",
        signal_honesty=5,
        newsworthiness_reasoning="Evergreen README.",
        newsworthiness=2,
        relevance=4,
        clarity=4,
        insight=4,
        context_use=4,
        lens_quality=4,
    )
    assert not item_passed_judge(low_news)

    perfect = JudgeItemScore(
        article_id="a2",
        faithfulness_reasoning="ok",
        faithfulness=5,
        signal_honesty_reasoning="ok",
        signal_honesty=5,
        newsworthiness_reasoning="ok",
        newsworthiness=5,
        relevance=5,
        clarity=5,
        insight=5,
        context_use=5,
        lens_quality=5,
    )
    card = build_scorecard_data(
        issue_date="2026-12-31",
        product_name="SourceProof AI",
        stories_considered=42,
        per_source_counts={"OpenAI News": 2, "arXiv cs.AI": 10},
        outcome=HealOutcome(status="ready", kept_items=[], dropped_items=[], scores_by_id={"a2": perfect}, overall_score=5.0),
        models={},
        prompt_versions={},
    )
    assert card["suspicious_leniency"] is True
    assert "suspicious leniency" in card["quality_flags"]
    assert card["stories_considered"] == 42
    assert card["per_source_counts"]["arXiv cs.AI"] == 10
