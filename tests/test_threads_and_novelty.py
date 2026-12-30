"""Unit tests for embeddings, story thread clustering, and novelty detection."""

from datetime import UTC, datetime, timedelta

from newsletter.rag.embeddings import cosine_similarity, fallback_hash_embedding, mean_vector
from newsletter.rag.threads import ThreadCandidate, cluster_articles_into_threads


def test_cosine_similarity_and_mean() -> None:
    assert round(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 4) == 1.0
    assert round(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 4) == 0.0
    assert mean_vector([[1.0, 3.0], [3.0, 1.0]]) == [2.0, 2.0]


def test_fallback_hash_embedding_is_deterministic() -> None:
    v1 = fallback_hash_embedding("sparse attention kernel", dimensions=64)
    v2 = fallback_hash_embedding("sparse attention kernel", dimensions=64)
    assert len(v1) == 64
    assert v1 == v2


def test_cluster_articles_merges_similar_and_counts_corroboration() -> None:
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    existing = [
        ThreadCandidate(
            id="thread-1",
            title="Model X Launch",
            centroid=[1.0, 0.0, 0.0],
            last_update_at=now - timedelta(days=2),
            sources={"OpenAI News"},
            recent_embeddings=[[1.0, 0.0, 0.0]],
        )
    ]
    articles = [
        ("a1", "Model X covered by TechCrunch", "TechCrunch AI", [0.99, 0.1, 0.0], now),
        ("a2", "Completely unrelated paper", "arXiv cs.AI", [0.0, 1.0, 0.0], now),
    ]
    assignments, updated_threads = cluster_articles_into_threads(
        articles, existing, threshold=0.85, window_days=30, now=now
    )
    assert assignments[0].thread_id == "thread-1"
    assert assignments[0].is_new_thread is False
    assert assignments[0].corroboration_count == 2
    assert assignments[1].is_new_thread is True
    assert len(updated_threads) == 2


def test_cluster_ignores_threads_older_than_window() -> None:
    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    old_thread = ThreadCandidate(
        id="old-1",
        title="Ancient News",
        centroid=[1.0, 0.0, 0.0],
        last_update_at=now - timedelta(days=45),
        sources={"Source A"},
    )
    assignments, _ = cluster_articles_into_threads(
        [("a1", "Similar title", "Source B", [1.0, 0.0, 0.0], now)],
        [old_thread],
        threshold=0.85,
        window_days=30,
        now=now,
    )
    assert assignments[0].is_new_thread is True
