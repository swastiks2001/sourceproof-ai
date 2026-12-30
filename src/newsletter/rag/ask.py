"""Archive RAG Q&A (`newsletter ask "question"`) with strict source citations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from newsletter.llm.client import LLMClient
from newsletter.rag.retrieve import retrieve_similar_articles


class AskAnswer(BaseModel):
    """Structured cited answer returned by the archive Q&A."""

    answer: str
    cited_urls: list[str] = Field(default_factory=list)


@dataclass
class AskResult:
    """Answer + source metadata for CLI display."""

    question: str
    answer: str
    sources: list[dict[str, Any]]


def ask_archive(
    question: str,
    *,
    k: int = 5,
    client: LLMClient | None = None,
    vectorstore: Any | None = None,
) -> AskResult:
    """Retrieve matching archive articles and answer strictly using cited sources."""
    hits = retrieve_similar_articles(question, k=k, vectorstore=vectorstore)
    if not hits:
        return AskResult(
            question=question,
            answer="No matching articles were found in the archive yet.",
            sources=[],
        )

    context_blocks = []
    sources: list[dict[str, Any]] = []
    for idx, hit in enumerate(hits, start=1):
        meta = hit["metadata"]
        url = str(meta.get("url") or "")
        source = str(meta.get("source") or "Unknown")
        published = str(meta.get("published_at") or "")
        context_blocks.append(f"[{idx}] Source: {source} ({published})\nURL: {url}\n{hit['content'][:1200]}")
        sources.append({"url": url, "source": source, "published_at": published})

    llm = client or LLMClient()
    system = (
        "Answer the user's question using ONLY the provided archive excerpts. "
        "Cite exact source URLs in cited_urls. If the excerpts do not answer the question, say so."
    )
    user = f"Question: {question}\n\nArchive excerpts:\n\n" + "\n\n---\n\n".join(context_blocks)
    resp = llm.invoke_structured(role="writer", system=system, user=user, schema=AskAnswer)
    return AskResult(question=question, answer=resp.answer, sources=sources)
