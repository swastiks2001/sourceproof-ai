"""Semantic retrieval helpers over PGVector."""

from __future__ import annotations

from typing import Any

from newsletter.rag.vectorstore import build_vectorstore


def retrieve_similar_articles(
    query: str,
    *,
    k: int = 5,
    vectorstore: Any | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top-k semantically similar articles with metadata and text snippets."""
    store = vectorstore or build_vectorstore(task_type="retrieval_query")
    docs_and_scores = store.similarity_search_with_score(query, k=k)
    results: list[dict[str, Any]] = []
    for doc, score in docs_and_scores:
        results.append(
            {
                "content": doc.page_content,
                "score": float(score),
                "metadata": dict(doc.metadata or {}),
            }
        )
    return results
