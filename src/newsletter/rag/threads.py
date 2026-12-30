"""Story thread clustering (RAG 1): attach articles to existing threads or open new ones."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from newsletter.rag.embeddings import cosine_similarity, mean_vector


@dataclass
class ThreadCandidate:
    """In-memory representation of an existing story thread."""

    id: str
    title: str
    centroid: list[float]
    last_update_at: datetime
    sources: set[str] = field(default_factory=set)
    recent_embeddings: list[list[float]] = field(default_factory=list)


@dataclass
class ThreadAssignment:
    """Result of clustering a single article."""

    article_id: str
    thread_id: str
    is_new_thread: bool
    similarity: float
    corroboration_count: int


def cluster_articles_into_threads(
    articles: list[tuple[str, str, str, list[float], datetime]],
    existing_threads: list[ThreadCandidate],
    *,
    threshold: float = 0.85,
    window_days: int = 30,
    now: datetime | None = None,
) -> tuple[list[ThreadAssignment], list[ThreadCandidate]]:
    """Assign `(article_id, title, source, embedding, published_at)` tuples to threads.

    Multiple distinct outlets covering the same thread increment `sources` (corroboration)
    rather than discarding duplicates.
    """
    ref_time = now or datetime.now(UTC)
    cutoff = ref_time - timedelta(days=window_days)
    active = [t for t in existing_threads if t.last_update_at >= cutoff]
    assignments: list[ThreadAssignment] = []

    for article_id, title, source, emb, published_at in articles:
        best_thread: ThreadCandidate | None = None
        best_sim = -1.0

        for thread in active:
            sims = [cosine_similarity(emb, thread.centroid)]
            sims.extend(cosine_similarity(emb, re_emb) for re_emb in thread.recent_embeddings[-3:])
            score = max(sims)
            if score > best_sim:
                best_sim = score
                best_thread = thread

        if best_thread is not None and best_sim >= threshold:
            best_thread.sources.add(source)
            best_thread.recent_embeddings.append(emb)
            best_thread.centroid = mean_vector([best_thread.centroid, emb])
            if published_at > best_thread.last_update_at:
                best_thread.last_update_at = published_at
            assignments.append(
                ThreadAssignment(
                    article_id=article_id,
                    thread_id=best_thread.id,
                    is_new_thread=False,
                    similarity=round(best_sim, 4),
                    corroboration_count=len(best_thread.sources),
                )
            )
        else:
            new_thread = ThreadCandidate(
                id=str(uuid.uuid4()),
                title=title,
                centroid=list(emb),
                last_update_at=published_at,
                sources={source},
                recent_embeddings=[list(emb)],
            )
            active.append(new_thread)
            existing_threads.append(new_thread)
            assignments.append(
                ThreadAssignment(
                    article_id=article_id,
                    thread_id=new_thread.id,
                    is_new_thread=True,
                    similarity=round(max(0.0, best_sim), 4),
                    corroboration_count=1,
                )
            )

    return assignments, existing_threads
