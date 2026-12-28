"""Shared retrieval layer for FastAPI, evaluation scripts, and MCP server.

Functions here intentionally avoid ``print()`` and log only via Python's
``logging`` module (stderr) so they remain safe in STDIO MCP server mode.
"""

from __future__ import annotations

import logging
import math
from functools import lru_cache
from typing import Sequence

from google import genai
from google.genai import types

from app.config import get_settings
from app.db import get_connection
from app.schemas import Citation, SearchResult, SourceItem, SourcesResponse

logger = logging.getLogger(__name__)


def _l2_normalize(vector: Sequence[float]) -> list[float]:
    """Normalize truncated Matryoshka embeddings to unit length."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return list(vector)
    return [v / norm for v in vector]


@lru_cache(maxsize=1)
def get_genai_client() -> genai.Client:
    """Return a cached Google GenAI client shared across requests."""
    settings = get_settings()
    return genai.Client(api_key=settings.gemini_api_key)


def embed_query(query: str) -> list[float]:
    """Embed a user search query with ``task_type='RETRIEVAL_QUERY'``."""
    settings = get_settings()
    client = get_genai_client()

    response = client.models.embed_content(
        model=settings.embedding_model,
        contents=query,
        config=types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=settings.embedding_dimensions,
        ),
    )

    if not response.embeddings or not response.embeddings[0].values:
        raise RuntimeError("Embedding API returned an empty embedding vector.")

    values = list(response.embeddings[0].values)
    if len(values) != settings.embedding_dimensions:
        raise RuntimeError(
            f"Expected {settings.embedding_dimensions}-dim query embedding, "
            f"got {len(values)}."
        )
    return _l2_normalize(values) if settings.embedding_dimensions != 3072 else values


def hybrid_search(
    query: str,
    top_k: int = 5,
    doc_set: str | None = None,
    rrf_k: int = 60,
    query_embedding: Sequence[float] | None = None,
) -> list[SearchResult]:
    """Run PostgreSQL RRF hybrid search (full-text + cosine vector similarity).

    Accepts an optional precomputed ``query_embedding`` so evaluation scripts
    can compare ``hybrid_search`` and ``vector_only_search`` on identical
    vectors without doubling Gemini API calls.
    """
    cleaned_query = query.strip()
    if not cleaned_query:
        return []

    vector = list(query_embedding) if query_embedding is not None else embed_query(cleaned_query)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id, doc_set, doc_version, title, section, url,
                    chunk_index, content, token_count,
                    fts_rank, vec_rank, cosine_similarity, rrf_score
                FROM hybrid_search(%s, %s::vector, %s, %s, %s);
                """,
                (cleaned_query, vector, top_k, rrf_k, doc_set),
            )
            rows = cur.fetchall()

    return [
        SearchResult(
            id=row[0],
            doc_set=row[1],
            doc_version=row[2],
            title=row[3],
            section=row[4],
            url=row[5],
            chunk_index=row[6],
            content=row[7],
            token_count=row[8],
            fts_rank=row[9],
            vec_rank=row[10],
            cosine_similarity=float(row[11]),
            rrf_score=float(row[12]),
        )
        for row in rows
    ]


def vector_only_search(
    query: str,
    top_k: int = 5,
    doc_set: str | None = None,
    query_embedding: Sequence[float] | None = None,
) -> list[SearchResult]:
    """Run dense cosine similarity search only (baseline for evaluation)."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return []

    vector = list(query_embedding) if query_embedding is not None else embed_query(cleaned_query)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id, doc_set, doc_version, title, section, url,
                    chunk_index, content, token_count, cosine_similarity
                FROM vector_search(%s::vector, %s, %s);
                """,
                (vector, top_k, doc_set),
            )
            rows = cur.fetchall()

    return [
        SearchResult(
            id=row[0],
            doc_set=row[1],
            doc_version=row[2],
            title=row[3],
            section=row[4],
            url=row[5],
            chunk_index=row[6],
            content=row[7],
            token_count=row[8],
            cosine_similarity=float(row[9]),
        )
        for row in rows
    ]


def get_section(doc_id: int) -> SearchResult | None:
    """Fetch a single indexed chunk by primary key ID (reused by MCP server)."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id, doc_set, doc_version, title, section, url,
                    chunk_index, content, token_count
                FROM documents
                WHERE id = %s;
                """,
                (doc_id,),
            )
            row = cur.fetchone()

    if not row:
        return None

    return SearchResult(
        id=row[0],
        doc_set=row[1],
        doc_version=row[2],
        title=row[3],
        section=row[4],
        url=row[5],
        chunk_index=row[6],
        content=row[7],
        token_count=row[8],
        cosine_similarity=1.0,
    )


def list_sources(doc_set: str | None = None) -> SourcesResponse:
    """Return metadata for all indexed documentation pages."""
    settings = get_settings()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    doc_set,
                    doc_version,
                    url,
                    MIN(title) AS title,
                    COUNT(*) AS chunk_count,
                    ARRAY_AGG(DISTINCT section ORDER BY section) AS sections
                FROM documents
                WHERE (%s::text IS NULL OR doc_set = %s::text)
                GROUP BY doc_set, doc_version, url
                ORDER BY doc_set, title, url;
                """,
                (doc_set, doc_set),
            )
            rows = cur.fetchall()

    items = [
        SourceItem(
            doc_set=row[0],
            doc_version=row[1],
            url=row[2],
            title=row[3],
            chunk_count=int(row[4]),
            sections=list(row[5] or []),
        )
        for row in rows
    ]

    total_chunks = sum(item.chunk_count for item in items)
    return SourcesResponse(
        doc_set=doc_set or (items[0].doc_set if items else settings.doc_set),
        doc_version=items[0].doc_version if items else settings.doc_version,
        total_docs=len(items),
        total_chunks=total_chunks,
        sources=items,
    )


def is_relevant(results: Sequence[SearchResult], threshold: float | None = None) -> bool:
    """Return True if at least one retrieved chunk clears the similarity threshold."""
    if not results:
        return False
    cutoff = get_settings().relevance_threshold if threshold is None else threshold
    return max(r.cosine_similarity for r in results) >= cutoff


def to_citations(results: Sequence[SearchResult]) -> list[Citation]:
    """Convert ranked chunks into lightweight citation payloads for SSE events."""
    return [
        Citation(
            id=r.id,
            title=r.title,
            section=r.section,
            url=r.url,
            cosine_similarity=round(r.cosine_similarity, 4),
            rrf_score=round(r.rrf_score, 4) if r.rrf_score is not None else None,
        )
        for r in results
    ]
