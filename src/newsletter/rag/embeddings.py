"""Embedding provider wrapper (Gemini gemini-embedding-001 at 768 dims)."""

from __future__ import annotations

import hashlib
import math
from typing import Protocol

from newsletter.config import Settings, get_settings


class Embedder(Protocol):
    """Protocol implemented by real and fake embedding providers."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def mean_vector(vectors: list[list[float]]) -> list[float]:
    """Compute element-wise mean vector (thread centroid)."""
    if not vectors:
        return []
    dim = len(vectors[0])
    total = [0.0] * dim
    for vec in vectors:
        for i, val in enumerate(vec):
            total[i] += val
    n = float(len(vectors))
    return [v / n for v in total]


def fallback_hash_embedding(text: str, dimensions: int = 768) -> list[float]:
    """Deterministic unit-ish vector used ONLY as emergency fallback if embedding API fails."""
    vec = [0.0] * dimensions
    tokens = text.lower().split()
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def article_embedding_text(title: str, summary: str, content: str, max_content_chars: int = 1500) -> str:
    """Build canonical embedding input: title + summary + first ~1500 chars of content."""
    parts = [title.strip(), summary.strip(), content.strip()[:max_content_chars]]
    return "\n\n".join(p for p in parts if p)


def running_mean_vector(centroid: list[float], member_count: int, new_vec: list[float]) -> list[float]:
    """Exact running-mean update: `(centroid * count + new_vec) / (count + 1)`."""
    if not centroid or member_count <= 0:
        return list(new_vec)
    n = float(member_count)
    denom = n + 1.0
    return [(c * n + v) / denom for c, v in zip(centroid, new_vec, strict=True)]


def build_google_embedder(
    settings: Settings | None = None,
    *,
    task_type: str = "retrieval_document",
) -> Embedder:
    """Instantiate GoogleGenerativeAIEmbeddings with explicit `task_type` and dimensions (<= 2000)."""
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    cfg = settings or get_settings()
    return GoogleGenerativeAIEmbeddings(
        model=cfg.embedding_model,
        google_api_key=cfg.google_api_key,
        output_dimensionality=cfg.embedding_dimensions,
        task_type=task_type,
    )
