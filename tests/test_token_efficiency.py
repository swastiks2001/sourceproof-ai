"""Unit tests verifying batched LLM call budget (<= 4 calls for a 7-item issue) & per-model caps."""

from pathlib import Path
from typing import Any

from pydantic import BaseModel

from newsletter.config import Settings
from newsletter.llm.client import LLMClient
from newsletter.llm.router import ModelRouter
from newsletter.llm.schemas import (
    EditorOutput,
    JudgeBatchOutput,
    JudgeItemScore,
    LensBatchOutput,
    RoleLensSet,
    WrittenBatchEntry,
    WrittenBatchOutput,
)
from newsletter.pipeline import pre_filter_candidates, run_daily_pipeline


def test_pre_filter_balances_source_types_without_github_bonus() -> None:
    from urllib.parse import urlsplit

    arts = [
        {"url": "https://github.com/org/repo1", "source": "GitHub Trending AI", "summary_raw": "x" * 300},
        {"url": "https://github.com/org/repo2", "source": "GitHub Trending AI", "summary_raw": "x" * 300},
        {"url": "https://openai.com/news/model", "source": "OpenAI News", "summary_raw": "short"},
        {"url": "https://techcrunch.com/ai-story", "source": "TechCrunch AI", "summary_raw": "short"},
    ]
    ranked = pre_filter_candidates(arts, ["github.com"], limit=2)
    urls = [a["url"] for a in ranked]
    assert "https://openai.com/news/model" in urls
    assert not all(urlsplit(u).netloc.lower().removeprefix("www.") == "github.com" for u in urls)


def test_full_7_item_issue_uses_only_4_llm_calls(tmp_path: Path) -> None:
    blurb = (
        "The team shipped open weights and evaluation scripts under Apache-2.0 with public documentation. "
        "Independent checks confirmed consistent results across standard benchmark suites and reproducible "
        "deployment instructions ready for immediate engineering evaluation."
    )
    items = [
        {
            "article_id": f"a{i}",
            "title": f"Story {i}",
            "url": "https://github.com/org/repo",
            "category": ["Open Source", "Research", "Models & Tools", "Industry & Funding", "Policy & Safety"][i % 5],
            "signal_score": 85,
            "signal_label": "Shipped & verifiable",
            "content": "Open weights and evaluation scripts shipped under Apache-2.0.",
            "receipt_urls": ["https://github.com/org/repo"],
            "artifacts": [{"kind": "repo", "verified": True, "url": "https://github.com/org/repo"}],
        }
        for i in range(7)
    ]

    class _FakeStructured:
        def __init__(self, schema: type[BaseModel]) -> None:
            self.schema = schema

        def invoke(self, _messages: Any) -> BaseModel:
            if self.schema is WrittenBatchOutput:
                return WrittenBatchOutput(
                    items=[
                        WrittenBatchEntry(
                            article_id=it["article_id"],
                            title=it["title"],
                            blurb=blurb,
                            receipt_urls=["https://github.com/org/repo"],
                        )
                        for it in items
                    ]
                )
            if self.schema is LensBatchOutput:
                return LensBatchOutput(
                    items=[
                        RoleLensSet(article_id=it["article_id"], lenses={"engineer": "Clean local serving."})
                        for it in items
                    ]
                )
            if self.schema is EditorOutput:
                return EditorOutput(
                    subject="Seven verified AI releases today",
                    intro="Calm brief.",
                    tldr=["Item 1", "Item 2", "Item 3"],
                    read_one_article_id="a0",
                    read_one_reason="Ships verified weights.",
                )
            if self.schema is JudgeBatchOutput:
                return JudgeBatchOutput(
                    items=[
                        JudgeItemScore(
                            article_id=it["article_id"],
                            faithfulness_reasoning="Grounded.",
                            faithfulness=5,
                            signal_honesty_reasoning="Matches repo.",
                            signal_honesty=5,
                            relevance=4,
                            clarity=4,
                            insight=4,
                            context_use=4,
                            lens_quality=4,
                            failure_tags=[],
                        )
                        for it in items
                    ]
                )
            raise AssertionError(f"Unexpected schema {self.schema}")

    class _FakeModel:
        def with_structured_output(self, schema: type[BaseModel]) -> _FakeStructured:
            return _FakeStructured(schema)

    settings = Settings(site_dir=tmp_path / "site", out_dir=tmp_path / "out", min_items=5, max_items=7)
    router = ModelRouter.from_yaml(settings.config_dir)
    llm = LLMClient(router=router, settings=settings, model_factory=lambda _c, _s: _FakeModel())

    result = run_daily_pipeline(items=items, dry_run=True, issue_date="2026-12-31", client=llm, persist=False)
    assert result["llm_calls"] == 4, f"Expected 4 batched calls for 7 items, got {result['llm_calls']}"


def test_per_model_cap_routes_to_fallback() -> None:
    router = ModelRouter(
        {
            "defaults": {"max_retries": 1},
            "roles": {
                "writer": {"provider": "google", "model": "limited-flash", "max_calls_per_run": 1, "fallback_role": "ranker"},
                "ranker": {"provider": "google", "model": "lite", "max_calls_per_run": 5, "fallback_role": None},
            },
        }
    )

    class _Out(BaseModel):
        val: str

    class _FakeS:
        def __init__(self, m: str) -> None:
            self.m = m

        def invoke(self, _msgs: Any) -> _Out:
            return _Out(val=self.m)

    class _FakeM:
        def __init__(self, m: str) -> None:
            self.m = m

        def with_structured_output(self, _schema: Any) -> _FakeS:
            return _FakeS(self.m)

    client = LLMClient(
        router=router,
        settings=Settings(max_llm_calls_per_run=10),
        model_factory=lambda cfg, _s: _FakeM(cfg.model or ""),
    )
    assert client.invoke_structured("writer", "s", "u", _Out).val == "limited-flash"
    # Second call hits writer's cap of 1 and automatically routes to `lite`.
    assert client.invoke_structured("writer", "s", "u", _Out).val == "lite"
