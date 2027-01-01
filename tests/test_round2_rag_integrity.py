"""Tests for Round 2 Section C: thread_sources, dry-run rollback, embedding failure skip, task_type & backup_pool."""

from pathlib import Path
from unittest.mock import MagicMock

from newsletter.pipeline import run_daily_from_db


def test_migration_009_defines_thread_sources_distinct_pk() -> None:
    sql = Path("src/newsletter/store/migrations/009_thread_sources.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS thread_sources" in sql
    assert "PRIMARY KEY (thread_id, source_name)" in sql
    assert "COUNT(*)" in sql


def test_run_daily_from_db_skips_clustering_when_embeddings_fail(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    called: dict[str, object] = {}

    class _BoomEmbedder:
        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            raise RuntimeError("Embedding quota exhausted")

        def embed_query(self, _text: str) -> list[float]:
            raise RuntimeError("Embedding quota exhausted")

    fake_articles = [
        {
            "id": "a1",
            "url": "https://openai.com/news/test",
            "title": "OpenAI ships feature",
            "source": "OpenAI News",
            "content": "Details here.",
            "summary_raw": "Summary.",
            "thread_id": None,
        }
    ]
    monkeypatch.setattr("newsletter.pipeline.count_articles_in_window", lambda **_k: (1, {"OpenAI News": 1}))
    monkeypatch.setattr("newsletter.pipeline.fetch_recent_articles", lambda **_k: fake_articles)
    monkeypatch.setattr("newsletter.pipeline.fetch_artifacts_for_article", lambda _id: [])
    monkeypatch.setattr(
        "newsletter.pipeline.rank_articles_batch",
        lambda arts, client: MagicMock(items=[]),
    )
    monkeypatch.setattr(
        "newsletter.pipeline.extract_signal_evidence_batch",
        lambda arts, client: MagicMock(items=[]),
    )
    monkeypatch.setattr(
        "newsletter.pipeline.create_thread_with_article",
        lambda **_k: (_ for _ in ()).throw(AssertionError("Must not write hash vectors to threads!")),
    )
    monkeypatch.setattr(
        "newsletter.pipeline.save_signal_and_claims",
        lambda **_k: (_ for _ in ()).throw(AssertionError("Dry run must not write signal_scores!")),
    )

    def _capture_daily(**kwargs):  # type: ignore[no-untyped-def]
        called.update(kwargs)
        return {"status": "ready", "overall_score": 4.0, "llm_calls": 2, "newsletter_id": None}

    monkeypatch.setattr("newsletter.pipeline.run_daily_pipeline", _capture_daily)

    res = run_daily_from_db(dry_run=True, limit=5, client=MagicMock(), embedder=_BoomEmbedder())
    assert res["status"] == "ready"
    assert "backup_pool" in called
    assert called["stories_considered"] == 1
    assert called["per_source_counts"] == {"OpenAI News": 1}


def test_rag_uses_clustering_and_retrieval_query_task_types() -> None:
    pipe_src = Path("src/newsletter/pipeline.py").read_text(encoding="utf-8")
    ret_src = Path("src/newsletter/rag/retrieve.py").read_text(encoding="utf-8")
    assert 'task_type="clustering"' in pipe_src
    assert 'task_type="retrieval_query"' in ret_src
