"""FastAPI entry point with CORS, per-IP rate limiting, and SSE streaming chat.

Endpoints:
- ``GET  /api/health``   — Database & model configuration health check
- ``GET  /api/sources``  — Indexed documentation metadata for UI sidebar
- ``GET  /api/evals``    — Saved evaluation metrics from ``eval_results.json``
- ``POST /api/chat``     — Server-Sent Events (SSE) grounded RAG streaming chat
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from app.config import BACKEND_DIR, get_settings
from app.db import close_pool, get_connection
from app.llm import NOT_FOUND_RESPONSE, stream_grounded_answer
from app.retrieval import (
    hybrid_search,
    is_relevant,
    list_sources,
    to_citations,
    vector_only_search,
)
from app.schemas import ChatRequest, HealthResponse, SourcesResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("app.main")


# ---------------------------------------------------------------------------
# Simple in-memory per-IP sliding-window rate limiter
# ---------------------------------------------------------------------------


class SlidingWindowRateLimiter:
    """Lightweight per-IP rate limiter suitable for single-instance free tiers."""

    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client_key: str) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)``."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._hits[client_key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
                return False, retry_after

            bucket.append(now)

            # Periodically prune stale IP keys to prevent unbounded growth
            if len(self._hits) > 1000:
                stale = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
                for key in stale:
                    del self._hits[key]

            return True, 0


def _get_client_ip(request: Request) -> str:
    """Resolve client IP behind reverse proxies (e.g. Render / Cloudflare)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _sse_event(event: str, data: dict[str, object]) -> str:
    """Format a single Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------------------
# Application setup
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    active_model = settings.groq_model if settings.llm_provider == "groq" else settings.llm_model
    logger.info(
        "Starting API | llm=%s/%s | embeddings=%s (%d-d) | threshold=%.2f",
        settings.llm_provider,
        active_model,
        settings.embedding_model,
        settings.embedding_dimensions,
        settings.relevance_threshold,
    )
    yield
    close_pool()


settings = get_settings()
rate_limiter = SlidingWindowRateLimiter(max_requests=settings.rate_limit_per_minute)

app = FastAPI(
    title="Technical Docs RAG Assistant API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Verify database connectivity and report active model configuration."""
    cfg = get_settings()
    active_model = cfg.groq_model if cfg.llm_provider == "groq" else cfg.llm_model

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM documents;")
                row = cur.fetchone()
                chunk_count = int(row[0]) if row else 0

        return HealthResponse(
            status="ok",
            database="connected",
            llm_provider=cfg.llm_provider,
            llm_model=active_model,
            embedding_model=cfg.embedding_model,
            indexed_chunks=chunk_count,
        )
    except Exception as exc:
        logger.warning("Health check DB error: %s", exc)
        return HealthResponse(
            status="degraded",
            database="error",
            llm_provider=cfg.llm_provider,
            llm_model=active_model,
            embedding_model=cfg.embedding_model,
            detail="Database connection failed.",
        )


@app.get("/api/sources", response_model=SourcesResponse)
def sources(doc_set: str | None = Query(default=None, max_length=100)) -> SourcesResponse:
    """Return indexed documentation sets, versions, and source URLs."""
    try:
        return list_sources(doc_set=doc_set)
    except Exception as exc:
        logger.exception("Failed to list sources: %s", exc)
        raise HTTPException(status_code=500, detail="Could not load indexed sources.") from exc


@app.get("/api/evals")
def evals() -> JSONResponse:
    """Serve saved Vector vs Hybrid evaluation results for the ``/evals`` page."""
    eval_path: Path = BACKEND_DIR / "eval_results.json"
    if not eval_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Evaluation results not generated yet. Run backend/scripts/evaluate.py in Section 4.",
        )

    try:
        data = json.loads(eval_path.read_text(encoding="utf-8"))
        return JSONResponse(content=data)
    except Exception as exc:
        logger.exception("Failed to read eval_results.json: %s", exc)
        raise HTTPException(status_code=500, detail="Could not parse evaluation results.") from exc


@app.post("/api/chat")
async def chat(request: Request, payload: ChatRequest) -> StreamingResponse:
    """Retrieve relevant doc chunks and stream a strictly grounded SSE answer."""
    client_ip = _get_client_ip(request)
    allowed, retry_after = rate_limiter.check(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Please wait {retry_after}s and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    async def event_stream() -> AsyncIterator[str]:
        overall_start = time.perf_counter()

        # 1. Run retrieval in a worker thread so the event loop stays responsive
        try:
            retrieval_start = time.perf_counter()
            search_fn = hybrid_search if payload.mode == "hybrid" else vector_only_search
            chunks = await asyncio.to_thread(
                search_fn,
                payload.question,
                payload.top_k,
                payload.doc_set,
            )
            retrieval_ms = round((time.perf_counter() - retrieval_start) * 1000, 1)
        except Exception as exc:
            logger.exception("Retrieval failed: %s", exc)
            yield _sse_event("error", {"message": "Search failed. Please try again."})
            yield _sse_event("done", {"not_found": True, "latency_ms": 0.0})
            return

        max_score = round(max((c.cosine_similarity for c in chunks), default=0.0), 4)
        relevant = is_relevant(chunks)

        # 2. Emit citations immediately before generation starts
        yield _sse_event(
            "sources",
            {
                "mode": payload.mode,
                "retrieval_ms": retrieval_ms,
                "max_score": max_score,
                "not_found": not relevant,
                "citations": [c.model_dump() for c in (to_citations(chunks) if relevant else [])],
            },
        )

        # 3. Short-circuit if below threshold (saves LLM quota & avoids hallucinations)
        if not relevant:
            yield _sse_event("delta", {"text": NOT_FOUND_RESPONSE})
            total_ms = round((time.perf_counter() - overall_start) * 1000, 1)
            yield _sse_event("done", {"not_found": True, "latency_ms": total_ms})
            return

        # 4. Stream synchronous LLM iterator through an asyncio.Queue via daemon thread
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, str | None]] = asyncio.Queue()

        def producer() -> None:
            try:
                for token in stream_grounded_answer(
                    question=payload.question,
                    chunks=chunks,
                    history=payload.history,
                ):
                    loop.call_soon_threadsafe(queue.put_nowait, ("delta", token))
            except Exception as exc:
                logger.exception("LLM streaming error: %s", exc)
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    ("error", "Answer generation failed. Please try again."),
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, ("end", None))

        threading.Thread(target=producer, daemon=True).start()

        full_text_parts: list[str] = []
        while True:
            kind, value = await queue.get()
            if kind == "end":
                break
            if kind == "error":
                yield _sse_event("error", {"message": value or "Generation error."})
                break
            if value:
                full_text_parts.append(value)
                yield _sse_event("delta", {"text": value})

        combined = "".join(full_text_parts).strip()
        is_not_found = combined == NOT_FOUND_RESPONSE
        total_ms = round((time.perf_counter() - overall_start) * 1000, 1)
        yield _sse_event("done", {"not_found": is_not_found, "latency_ms": total_ms})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
