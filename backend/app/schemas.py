"""Pydantic v2 request and response schemas for the RAG backend."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class SearchResult(BaseModel):
    """A single retrieved documentation chunk with ranking metadata."""

    id: int
    doc_set: str
    doc_version: str
    title: str
    section: str
    url: str
    chunk_index: int
    content: str
    token_count: int
    cosine_similarity: float
    fts_rank: int | None = None
    vec_rank: int | None = None
    rrf_score: float | None = None


class Citation(BaseModel):
    """Compact citation metadata sent to the frontend before streaming starts."""

    id: int
    title: str
    section: str
    url: str
    cosine_similarity: float
    rrf_score: float | None = None


class ChatMessage(BaseModel):
    """Single message from recent conversation history for follow-up questions."""

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    """Payload for ``POST /api/chat`` (SSE streaming)."""

    question: str = Field(..., min_length=1, max_length=2000)
    doc_set: str | None = Field(default=None, max_length=100)
    top_k: int = Field(default=5, ge=1, le=10)
    mode: Literal["hybrid", "vector"] = "hybrid"
    history: list[ChatMessage] = Field(default_factory=list, max_length=6)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Question cannot be blank.")
        return cleaned


class SourceItem(BaseModel):
    """Metadata describing one indexed documentation page."""

    url: str
    title: str
    doc_set: str
    doc_version: str
    chunk_count: int
    sections: list[str]


class SourcesResponse(BaseModel):
    """Summary of the indexed documentation corpus for UI sidebar & MCP."""

    doc_set: str
    doc_version: str
    total_docs: int
    total_chunks: int
    sources: list[SourceItem]


class HealthResponse(BaseModel):
    """Service health check payload."""

    status: Literal["ok", "degraded"]
    database: Literal["connected", "error"]
    llm_provider: str
    llm_model: str
    embedding_model: str
    indexed_chunks: int | None = None
    detail: str | None = None
