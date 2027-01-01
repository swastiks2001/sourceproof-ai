"""PGVector store wrapper backed by Supabase Postgres (`articles` collection, 768-dim cosine HNSW)."""

from __future__ import annotations

from typing import Any

from newsletter.config import Settings, get_settings
from newsletter.rag.embeddings import Embedder, article_embedding_text, build_google_embedder

COLLECTION_NAME = "articles"


def build_vectorstore(
    *,
    embedder: Embedder | None = None,
    settings: Settings | None = None,
    task_type: str = "retrieval_document",
) -> Any:
    """Return a LangChain PGVector instance pointing at the configured Supabase Session Pooler."""
    from langchain_postgres import PGVector

    cfg = settings or get_settings()
    if not cfg.database_url:
        raise RuntimeError("DATABASE_URL must be set to initialize PGVector.")

    conn_url = cfg.database_url
    if conn_url.startswith("postgresql://"):
        conn_url = conn_url.replace("postgresql://", "postgresql+psycopg://", 1)

    return PGVector(
        embeddings=embedder or build_google_embedder(cfg, task_type=task_type),
        collection_name=COLLECTION_NAME,
        connection=conn_url,
        use_jsonb=True,
    )


def index_articles(
    articles: list[dict[str, Any]],
    *,
    vectorstore: Any | None = None,
    settings: Settings | None = None,
) -> int:
    """Upsert article documents into the `articles` PGVector collection."""
    if not articles:
        return 0
    from langchain_core.documents import Document

    store = vectorstore or build_vectorstore(settings=settings)
    docs: list[Document] = []
    ids: list[str] = []
    for art in articles:
        article_id = str(art["id"])
        text = article_embedding_text(
            str(art.get("title", "")),
            str(art.get("summary_raw", "")),
            str(art.get("content", "")),
        )
        metadata = {
            "article_id": article_id,
            "thread_id": str(art["thread_id"]) if art.get("thread_id") else None,
            "source": str(art.get("source", "")),
            "published_at": str(art["published_at"]) if art.get("published_at") else None,
            "url": str(art.get("url", "")),
        }
        docs.append(Document(page_content=text, metadata=metadata))
        ids.append(article_id)
    store.add_documents(docs, ids=ids)
    return len(docs)
