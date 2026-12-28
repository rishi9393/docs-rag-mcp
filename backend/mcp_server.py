"""MCP Server (SDK v2) exposing the indexed technical docs hybrid search.

Uses ``from mcp.server import MCPServer`` (MCP Python SDK v2 — NOT the legacy
``FastMCP`` import). All logging goes strictly to ``stderr`` via Python's
``logging`` module; ``stdout`` is reserved exclusively for STDIO JSON-RPC.

Exposed tools:
- ``search_docs(query: str, top_k: int = 5)`` — RRF hybrid search over docs
- ``get_section(doc_id: int)`` — Full chunk text & metadata for a chunk ID
- ``list_sources()`` — Indexed doc sets, versions, counts, and source URLs

Test interactively:
    uv run mcp dev mcp_server.py
    # or inside backend/.venv:
    python -m mcp dev mcp_server.py
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

# Configure logging strictly to stderr BEFORE any imports that might log.
# NEVER call print() in a STDIO MCP server — stdout carries JSON-RPC frames.
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("mcp_server")

# Ensure backend/ is importable regardless of the caller's working directory
# (e.g., Cursor / Claude Desktop launches from an arbitrary cwd).
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from mcp.server import MCPServer  # noqa: E402

from app.db import close_pool  # noqa: E402
from app.retrieval import (  # noqa: E402
    get_section as fetch_section_by_id,
    hybrid_search,
    list_sources as fetch_indexed_sources,
)

mcp = MCPServer("docs-rag-mcp")


@mcp.tool()
def search_docs(query: str, top_k: int = 5) -> dict[str, Any]:
    """Search the indexed technical documentation using Hybrid RRF search.

    Combines PostgreSQL full-text search (GIN) and dense pgvector cosine
    similarity (HNSW) via Reciprocal Rank Fusion (RRF). Use the returned ``id``
    values with ``get_section(doc_id)`` when you need the full chunk text.

    Args:
        query: Technical question or exact API symbol (e.g., "OAuth2PasswordBearer").
        top_k: Number of ranked chunks to return (clamped between 1 and 10).
    """
    cleaned_query = query.strip()
    if not cleaned_query:
        return {"query": "", "count": 0, "results": [], "error": "Query cannot be empty."}

    safe_top_k = max(1, min(10, int(top_k)))
    logger.info("Tool search_docs called | query=%r | top_k=%d", cleaned_query[:80], safe_top_k)

    results = hybrid_search(query=cleaned_query, top_k=safe_top_k)
    return {
        "query": cleaned_query,
        "count": len(results),
        "results": [
            {
                "id": item.id,
                "title": item.title,
                "section": item.section,
                "url": item.url,
                "doc_set": item.doc_set,
                "doc_version": item.doc_version,
                "cosine_similarity": round(item.cosine_similarity, 4),
                "rrf_score": round(item.rrf_score, 4) if item.rrf_score is not None else None,
                "fts_rank": item.fts_rank,
                "vec_rank": item.vec_rank,
                "content": item.content,
            }
            for item in results
        ],
    }


@mcp.tool()
def get_section(doc_id: int) -> dict[str, Any]:
    """Fetch the full Markdown content and citation metadata for one doc chunk.

    Args:
        doc_id: Primary key ``id`` returned by ``search_docs``.
    """
    if doc_id <= 0:
        return {
            "found": False,
            "doc_id": doc_id,
            "error": "doc_id must be a positive integer.",
        }

    logger.info("Tool get_section called | doc_id=%d", doc_id)
    chunk = fetch_section_by_id(doc_id)
    if chunk is None:
        return {
            "found": False,
            "doc_id": doc_id,
            "message": f"No documentation section found with id={doc_id}.",
        }

    return {
        "found": True,
        "id": chunk.id,
        "doc_set": chunk.doc_set,
        "doc_version": chunk.doc_version,
        "title": chunk.title,
        "section": chunk.section,
        "url": chunk.url,
        "chunk_index": chunk.chunk_index,
        "token_count": chunk.token_count,
        "content": chunk.content,
    }


@mcp.tool()
def list_sources() -> dict[str, Any]:
    """List the indexed documentation set, version, totals, and source URLs.

    Useful for checking which documentation topics are available before running
    targeted ``search_docs`` queries.
    """
    logger.info("Tool list_sources called")
    summary = fetch_indexed_sources()
    return summary.model_dump()


def main() -> None:
    """Run the MCP server over STDIO transport (default for Cursor / Claude)."""
    logger.info("Starting docs-rag-mcp server over STDIO...")
    try:
        mcp.run()
    finally:
        close_pool()
        logger.info("Stopped docs-rag-mcp server.")


if __name__ == "__main__":
    main()
