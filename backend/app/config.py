"""Environment-backed application configuration using Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Typed runtime settings loaded from ``backend/.env`` and process env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database (Supabase PostgreSQL + pgvector) ---
    database_url: str = Field(..., alias="DATABASE_URL")

    # --- Embeddings (Gemini free tier) ---
    gemini_api_key: str = Field(..., alias="GEMINI_API_KEY")
    embedding_model: str = Field(default="gemini-embedding-001", alias="EMBEDDING_MODEL")
    embedding_dimensions: int = Field(default=768, ge=128, le=3072, alias="EMBEDDING_DIMENSIONS")

    # --- LLM Generation (Gemini default, optional Groq free tier) ---
    llm_provider: Literal["gemini", "groq"] = Field(default="gemini", alias="LLM_PROVIDER")
    llm_model: str = Field(default="gemini-3.5-flash-lite", alias="LLM_MODEL")
    groq_api_key: str | None = Field(default=None, alias="GROQ_API_KEY")
    groq_model: str = Field(default="llama-3.3-70b-versatile", alias="GROQ_MODEL")

    # --- Retrieval & Grounding ---
    # L2-normalized gemini-embedding-001 cosine scores for relevant FastAPI doc
    # chunks typically sit around 0.65-0.85; off-topic queries often land ~0.50-0.57.
    relevance_threshold: float = Field(default=0.60, ge=0.0, le=1.0, alias="RELEVANCE_THRESHOLD")
    top_k_default: int = Field(default=5, ge=1, le=10, alias="TOP_K_DEFAULT")

    # --- Indexed Doc Metadata ---
    doc_set: str = Field(default="fastapi", alias="DOC_SET")
    doc_version: str = Field(default="latest", alias="DOC_VERSION")
    doc_base_url: str = Field(default="https://fastapi.tiangolo.com", alias="DOC_BASE_URL")

    # --- API Server ---
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")
    rate_limit_per_minute: int = Field(default=20, ge=1, le=300, alias="RATE_LIMIT_PER_MINUTE")

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        return origins or ["http://localhost:3000"]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton ``Settings`` instance."""
    return Settings()  # type: ignore[call-arg]
