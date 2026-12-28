"""Heading-aware Markdown ingestion pipeline for PostgreSQL + pgvector.

Pipeline steps:
1. Discover local Markdown (.md / .mdx) files under ``--docs-dir``.
2. Parse optional YAML-style frontmatter (title, url, doc_set, version).
3. Split content by Markdown headings while respecting fenced code blocks,
   targeting ~500 tokens per chunk with configurable overlap inside sections.
4. Generate embeddings in rate-limit-safe batches via Google GenAI
   (``gemini-embedding-001`` with Matryoshka truncation to 768 dims + L2 norm).
5. Upsert idempotently into PostgreSQL using SHA-256 content hashes.
6. Optionally run a CLI verification summary and live ``hybrid_search`` query.

Usage examples:
    python scripts/ingest.py --docs-dir data/docs --dry-run
    python scripts/ingest.py --docs-dir data/docs --doc-set fastapi --base-url https://fastapi.tiangolo.com
    python scripts/ingest.py --verify-only --query "How does OAuth2PasswordBearer work?"
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import math
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from dotenv import load_dotenv

# Configure structured stderr logging (keeps stdout clean for CLI summaries)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ingest")

# Regex patterns for Markdown parsing
FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*\r?\n?", re.DOTALL)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
HEADING_ANCHOR_RE = re.compile(r"\s*\{[^}]*\}\s*$")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def clean_heading_text(raw_heading: str) -> str:
    """Remove MkDocs/MDX custom anchor suffixes like ``{ #my-heading }``."""
    return HEADING_ANCHOR_RE.sub("", raw_heading).strip()


@dataclass(frozen=True)
class DocumentChunk:
    """Represents a single chunk ready for embedding and database upsert."""

    doc_set: str
    doc_version: str
    title: str
    section: str
    url: str
    chunk_index: int
    content: str
    token_count: int
    content_hash: str

    def embedding_text(self) -> str:
        """Build context-enriched text for embedding.

        Prepending document title and section breadcrumb improves retrieval
        accuracy when a chunk uses pronouns or omits the topic name.
        """
        header = f"Document: {self.title}\nSection: {self.section}"
        return f"{header}\n\n{self.content}"


# ---------------------------------------------------------------------------
# Token estimation & normalization helpers
# ---------------------------------------------------------------------------


def estimate_tokens(text: str) -> int:
    """Fast, offline token estimate (~4 characters per token for English/code)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def compute_content_hash(doc_set: str, url: str, section: str, content: str) -> str:
    """Compute a deterministic SHA-256 hash to skip unchanged chunks."""
    payload = f"{doc_set}\x1f{url}\x1f{section}\x1f{content}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def l2_normalize(vector: Sequence[float]) -> list[float]:
    """Normalize a vector to unit length.

    Required when truncating gemini-embedding-001 from 3072 to 768 dimensions
    so cosine distance (<=>) produces exact similarity scores.
    """
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return list(vector)
    return [v / norm for v in vector]


# ---------------------------------------------------------------------------
# Markdown loading & heading-aware chunking
# ---------------------------------------------------------------------------


def parse_frontmatter(raw_text: str) -> tuple[dict[str, str], str]:
    """Extract simple ``key: value`` YAML frontmatter without extra dependencies."""
    match = FRONTMATTER_RE.match(raw_text)
    if not match:
        return {}, raw_text

    metadata: dict[str, str] = {}
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        metadata[key.strip().lower()] = value.strip().strip("'\"")

    return metadata, raw_text[match.end() :]


def derive_doc_url(file_path: Path, docs_dir: Path, base_url: str) -> str:
    """Convert a local Markdown file path into a clean canonical source URL."""
    relative = file_path.relative_to(docs_dir).with_suffix("")
    slug = relative.as_posix()
    if slug.endswith("/index"):
        slug = slug[: -len("/index")]
    elif slug == "index":
        slug = ""

    clean_base = base_url.rstrip("/")
    return f"{clean_base}/{slug}/" if slug else f"{clean_base}/"


def derive_title(metadata: dict[str, str], body: str, file_path: Path) -> str:
    """Resolve document title from frontmatter, first H1 heading, or filename."""
    if metadata.get("title"):
        return metadata["title"]

    in_fence = False
    fence_marker = ""
    for line in body.splitlines():
        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker[0]
            elif marker[0] == fence_marker:
                in_fence = False
            continue
        if in_fence:
            continue

        heading_match = HEADING_RE.match(line)
        if heading_match and len(heading_match.group(1)) == 1:
            return clean_heading_text(heading_match.group(2))

    return file_path.stem.replace("-", " ").replace("_", " ").title()


def split_markdown_into_sections(body: str) -> list[tuple[str, str]]:
    """Split Markdown body by headings while keeping fenced code blocks intact.

    Returns a list of ``(section_breadcrumb, section_content)`` tuples.
    """
    sections: list[tuple[str, str]] = []
    heading_stack: list[tuple[int, str]] = []
    current_lines: list[str] = []
    current_breadcrumb = "Overview"

    in_fence = False
    fence_char = ""
    fence_len = 0

    def flush() -> None:
        text = "\n".join(current_lines).strip()
        if text:
            sections.append((current_breadcrumb, text))
        current_lines.clear()

    for line in body.splitlines():
        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
                fence_char = ""
                fence_len = 0
            current_lines.append(line)
            continue

        if not in_fence:
            heading_match = HEADING_RE.match(line)
            if heading_match:
                flush()
                level = len(heading_match.group(1))
                heading_text = clean_heading_text(heading_match.group(2))

                # Pop headings of equal or deeper level to maintain breadcrumb path
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, heading_text))

                # Exclude H1 from breadcrumb to avoid repeating the document title
                if len(heading_stack) > 1:
                    current_breadcrumb = " > ".join(h[1] for h in heading_stack[1:])
                elif level == 1:
                    current_breadcrumb = "Overview"
                else:
                    current_breadcrumb = heading_stack[0][1]
                continue

        current_lines.append(line)

    flush()
    return sections


def split_into_blocks(section_text: str) -> list[str]:
    """Split a section into atomic blocks (paragraphs and intact code blocks)."""
    blocks: list[str] = []
    buffer: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    def flush() -> None:
        joined = "\n".join(buffer).strip()
        if joined:
            blocks.append(joined)
        buffer.clear()

    for line in section_text.splitlines():
        fence_match = FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                flush()
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                buffer.append(line)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                buffer.append(line)
                flush()
                in_fence = False
                fence_char = ""
                fence_len = 0
            else:
                buffer.append(line)
            continue

        if in_fence:
            buffer.append(line)
        elif not line.strip():
            flush()
        else:
            buffer.append(line)

    flush()
    return blocks


def hard_split_block(block: str, max_tokens: int) -> list[str]:
    """Split an oversized single block (e.g., giant paragraph or code snippet)."""
    max_chars = max_tokens * 4
    if len(block) <= max_chars:
        return [block]

    parts: list[str] = []
    lines = block.splitlines()
    current: list[str] = []
    current_len = 0

    for line in lines:
        line_len = len(line) + 1
        if current and current_len + line_len > max_chars:
            parts.append("\n".join(current).strip())
            current = []
            current_len = 0
        if line_len > max_chars:
            # Extremely long single line: slice strictly by character budget
            for start in range(0, len(line), max_chars):
                parts.append(line[start : start + max_chars].strip())
        else:
            current.append(line)
            current_len += line_len

    if current:
        parts.append("\n".join(current).strip())

    return [p for p in parts if p]


def chunk_section(
    section_text: str,
    target_tokens: int = 500,
    overlap_tokens: int = 60,
    min_tokens: int = 20,
) -> list[str]:
    """Pack section blocks into ~target_tokens chunks with block-level overlap."""
    raw_blocks = split_into_blocks(section_text)
    blocks: list[str] = []
    for block in raw_blocks:
        blocks.extend(hard_split_block(block, target_tokens))

    if not blocks:
        return []

    chunks: list[str] = []
    current_blocks: list[str] = []
    current_tokens = 0

    for block in blocks:
        block_tokens = estimate_tokens(block)

        if current_blocks and current_tokens + block_tokens > target_tokens:
            chunks.append("\n\n".join(current_blocks).strip())

            # Carry over trailing blocks up to overlap_tokens for continuity
            overlap_blocks: list[str] = []
            overlap_sum = 0
            for prev_block in reversed(current_blocks):
                prev_tokens = estimate_tokens(prev_block)
                if overlap_blocks and overlap_sum + prev_tokens > overlap_tokens:
                    break
                if prev_tokens <= overlap_tokens * 2:
                    overlap_blocks.insert(0, prev_block)
                    overlap_sum += prev_tokens
                else:
                    break

            current_blocks = overlap_blocks
            current_tokens = overlap_sum

        current_blocks.append(block)
        current_tokens += block_tokens

    if current_blocks:
        final_chunk = "\n\n".join(current_blocks).strip()
        # Avoid tiny orphan tail chunks by merging into the previous chunk if small
        if chunks and estimate_tokens(final_chunk) < min_tokens:
            chunks[-1] = f"{chunks[-1]}\n\n{final_chunk}".strip()
        else:
            chunks.append(final_chunk)

    return chunks


def load_and_chunk_docs(
    docs_dir: Path,
    doc_set: str,
    doc_version: str,
    base_url: str,
    target_tokens: int,
    overlap_tokens: int,
    max_files: int | None = None,
) -> tuple[list[DocumentChunk], int]:
    """Walk ``docs_dir``, parse Markdown files, and produce ``DocumentChunk`` objects."""
    if not docs_dir.exists():
        raise FileNotFoundError(f"Docs directory not found: {docs_dir}")

    md_files = sorted(
        p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() in {".md", ".mdx"}
    )
    if max_files is not None:
        md_files = md_files[:max_files]

    if not md_files:
        raise ValueError(f"No .md/.mdx files found in {docs_dir}")

    all_chunks: list[DocumentChunk] = []

    for file_path in md_files:
        raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        if not raw_text.strip():
            continue

        metadata, body = parse_frontmatter(raw_text)
        file_doc_set = metadata.get("doc_set", doc_set)
        file_version = metadata.get("version", doc_version)
        file_url = metadata.get("url") or derive_doc_url(file_path, docs_dir, base_url)
        file_title = derive_title(metadata, body, file_path)

        sections = split_markdown_into_sections(body)
        if not sections:
            continue

        # Track chunk index per section so (doc_set, url, section, chunk_index) is unique
        # even if two headings share identical names on the same page.
        section_counters: dict[str, int] = {}

        for section_name, section_text in sections:
            text_chunks = chunk_section(
                section_text,
                target_tokens=target_tokens,
                overlap_tokens=overlap_tokens,
            )
            for text in text_chunks:
                idx = section_counters.get(section_name, 0)
                section_counters[section_name] = idx + 1

                chunk = DocumentChunk(
                    doc_set=file_doc_set,
                    doc_version=file_version,
                    title=file_title,
                    section=section_name,
                    url=file_url,
                    chunk_index=idx,
                    content=text,
                    token_count=estimate_tokens(text),
                    content_hash=compute_content_hash(file_doc_set, file_url, section_name, text),
                )
                all_chunks.append(chunk)

    return all_chunks, len(md_files)


# ---------------------------------------------------------------------------
# Batched Gemini embeddings with retry/backoff
# ---------------------------------------------------------------------------


def embed_texts_with_retry(
    client: object,
    texts: Sequence[str],
    model: str,
    dimensions: int,
    task_type: str = "RETRIEVAL_DOCUMENT",
    max_retries: int = 5,
    base_delay: float = 2.0,
) -> list[list[float]]:
    """Embed a batch of texts using google-genai with exponential backoff."""
    from google.genai import types

    config = types.EmbedContentConfig(
        task_type=task_type,
        output_dimensionality=dimensions,
    )

    for attempt in range(1, max_retries + 1):
        try:
            response = client.models.embed_content(  # type: ignore[attr-defined]
                model=model,
                contents=list(texts),
                config=config,
            )
            raw_embeddings = response.embeddings
            if raw_embeddings is None or len(raw_embeddings) != len(texts):
                raise RuntimeError(
                    f"Embedding count mismatch: expected {len(texts)}, "
                    f"got {0 if raw_embeddings is None else len(raw_embeddings)}"
                )

            vectors: list[list[float]] = []
            for item in raw_embeddings:
                values = list(item.values)
                if len(values) != dimensions:
                    raise RuntimeError(
                        f"Expected {dimensions}-dim embedding, got {len(values)}. "
                        "Ensure schema.sql VECTOR(N) matches EMBEDDING_DIMENSIONS."
                    )
                # Normalize truncated Matryoshka vectors for accurate cosine similarity
                vectors.append(l2_normalize(values) if dimensions != 3072 else values)
            return vectors

        except Exception as exc:
            err_msg = str(exc)
            retryable = any(
                token in err_msg.upper()
                for token in ("429", "RESOURCE_EXHAUSTED", "RATE", "500", "502", "503", "504", "TIMEOUT")
            )
            if not retryable or attempt == max_retries:
                raise

            sleep_for = base_delay * (2 ** (attempt - 1)) + random.uniform(0.0, 1.0)
            # Honor server-provided retryDelay if present (e.g. 'retryDelay': '34s')
            delay_match = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", err_msg)
            if delay_match:
                sleep_for = max(sleep_for, float(delay_match.group(1)) + 1.5)
            # Also honor "Please retry in Xs" text hints
            please_match = re.search(r"Please retry in\s+(\d+(?:\.\d+)?)s", err_msg, re.IGNORECASE)
            if please_match:
                sleep_for = max(sleep_for, float(please_match.group(1)) + 1.5)
            logger.warning(
                "Embedding batch failed (attempt %d/%d): %s — retrying in %.1fs",
                attempt,
                max_retries,
                err_msg.splitlines()[0][:120],
                sleep_for,
            )
            time.sleep(sleep_for)

    raise RuntimeError("Unreachable retry state")


def batched(items: Sequence[DocumentChunk], batch_size: int) -> Iterable[Sequence[DocumentChunk]]:
    """Yield fixed-size slices of a sequence."""
    for start in range(0, len(items), batch_size):
        yield items[start : start + batch_size]


# ---------------------------------------------------------------------------
# PostgreSQL persistence & verification
# ---------------------------------------------------------------------------


def fetch_existing_hashes(conn: object, doc_set: str) -> dict[tuple[str, str, str, int], str]:
    """Load existing content hashes for a doc_set to skip unchanged chunks."""
    with conn.cursor() as cur:  # type: ignore[attr-defined]
        cur.execute(
            """
            SELECT doc_set, url, section, chunk_index, content_hash
            FROM documents
            WHERE doc_set = %s
            """,
            (doc_set,),
        )
        return {(row[0], row[1], row[2], row[3]): row[4] for row in cur.fetchall()}


def upsert_batch(
    conn: object,
    chunks: Sequence[DocumentChunk],
    embeddings: Sequence[list[float]],
) -> None:
    """Upsert a batch of chunks and embeddings into PostgreSQL."""
    sql = """
        INSERT INTO documents (
            doc_set, doc_version, title, section, url,
            chunk_index, content, token_count, content_hash, embedding
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (doc_set, url, section, chunk_index)
        DO UPDATE SET
            doc_version  = EXCLUDED.doc_version,
            title        = EXCLUDED.title,
            content      = EXCLUDED.content,
            token_count  = EXCLUDED.token_count,
            content_hash = EXCLUDED.content_hash,
            embedding    = EXCLUDED.embedding
        WHERE documents.content_hash IS DISTINCT FROM EXCLUDED.content_hash;
    """
    rows = [
        (
            chunk.doc_set,
            chunk.doc_version,
            chunk.title,
            chunk.section,
            chunk.url,
            chunk.chunk_index,
            chunk.content,
            chunk.token_count,
            chunk.content_hash,
            vector,
        )
        for chunk, vector in zip(chunks, embeddings, strict=True)
    ]
    with conn.cursor() as cur:  # type: ignore[attr-defined]
        cur.executemany(sql, rows)
    conn.commit()  # type: ignore[attr-defined]


def run_verification(
    database_url: str,
    query: str | None = None,
    gemini_api_key: str | None = None,
    embedding_model: str = "gemini-embedding-001",
    dimensions: int = 768,
    doc_set: str | None = None,
    top_k: int = 5,
) -> None:
    """Print database summary stats and optionally test ``hybrid_search``."""
    import psycopg
    from pgvector.psycopg import register_vector

    with psycopg.connect(database_url) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    doc_set,
                    doc_version,
                    COUNT(*) AS chunks,
                    COUNT(DISTINCT url) AS docs,
                    ROUND(AVG(token_count)) AS avg_tokens
                FROM documents
                GROUP BY doc_set, doc_version
                ORDER BY doc_set, doc_version;
                """
            )
            stats = cur.fetchall()

            print("\n=== Database Summary ===")
            if not stats:
                print("No rows found in `documents`. Run ingestion first.")
                return
            for ds, dv, chunk_cnt, doc_cnt, avg_tok in stats:
                print(
                    f"  doc_set={ds} | version={dv} | docs={doc_cnt} | "
                    f"chunks={chunk_cnt} | avg_tokens={int(avg_tok)}"
                )

            cur.execute(
                """
                SELECT indexname
                FROM pg_indexes
                WHERE tablename = 'documents'
                ORDER BY indexname;
                """
            )
            indexes = [row[0] for row in cur.fetchall()]
            print(f"  indexes: {', '.join(indexes)}")

        if not query:
            return

        if not gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required to run a --query verification.")

        from google import genai

        client = genai.Client(api_key=gemini_api_key)
        query_vector = embed_texts_with_retry(
            client=client,
            texts=[query],
            model=embedding_model,
            dimensions=dimensions,
            task_type="RETRIEVAL_QUERY",
        )[0]

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, title, section, url, fts_rank, vec_rank, cosine_similarity, rrf_score
                FROM hybrid_search(%s, %s::vector, %s, 60, %s);
                """,
                (query, query_vector, top_k, doc_set),
            )
            results = cur.fetchall()

        print(f"\n=== hybrid_search Verification: {query!r} ===")
        if not results:
            print("No matching results.")
            return
        for rank, (doc_id, title, section, url, fts_r, vec_r, cos_sim, rrf) in enumerate(
            results, start=1
        ):
            print(
                f"  #{rank} [id={doc_id}] rrf={rrf:.4f} cos={cos_sim:.4f} "
                f"(fts_rank={fts_r}, vec_rank={vec_r})\n"
                f"     {title} > {section}\n"
                f"     {url}"
            )


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Chunk local Markdown docs, embed with Gemini, and upsert into pgvector."
    )
    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=Path("data/docs"),
        help="Folder containing .md/.mdx files (default: data/docs).",
    )
    parser.add_argument(
        "--doc-set",
        default=None,
        help="Logical name of the documentation set (default: DOC_SET env or 'fastapi').",
    )
    parser.add_argument(
        "--doc-version",
        default=None,
        help="Documentation version label (default: DOC_VERSION env or 'latest').",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Base URL for generating citations when frontmatter lacks 'url' "
        "(default: DOC_BASE_URL env or 'https://fastapi.tiangolo.com').",
    )
    parser.add_argument(
        "--target-tokens",
        type=int,
        default=500,
        help="Target chunk size in estimated tokens (default: 500).",
    )
    parser.add_argument(
        "--overlap-tokens",
        type=int,
        default=60,
        help="Overlap between consecutive chunks in a section (default: 60).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=20,
        help="Chunks per embedding API call (default: 20, safe for free tier).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=13.0,
        help="Seconds to sleep between embedding batches (default: 13.0, safe for 100/min free tier).",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=None,
        help="Optional cap on number of Markdown files to ingest.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-embed and overwrite chunks even when content_hash is unchanged.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and chunk documents locally without calling Gemini or Postgres.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Skip ingestion and only run DB summary / optional --query check.",
    )
    parser.add_argument(
        "--query",
        default=None,
        help="Optional test query to run against hybrid_search() after ingestion.",
    )
    return parser


def main() -> int:
    # Load backend/.env if present (works whether invoked from repo root or backend/)
    script_dir = Path(__file__).resolve().parent
    load_dotenv(script_dir.parent / ".env")
    load_dotenv()

    args = build_parser().parse_args()

    doc_set = args.doc_set or os.getenv("DOC_SET", "fastapi")
    doc_version = args.doc_version or os.getenv("DOC_VERSION", "latest")
    base_url = args.base_url or os.getenv("DOC_BASE_URL", "https://fastapi.tiangolo.com")
    embedding_model = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
    dimensions = int(os.getenv("EMBEDDING_DIMENSIONS", "768"))
    database_url = os.getenv("DATABASE_URL")
    gemini_api_key = os.getenv("GEMINI_API_KEY")

    if args.verify_only:
        if not database_url:
            logger.error("DATABASE_URL is missing. Set it in backend/.env.")
            return 1
        run_verification(
            database_url=database_url,
            query=args.query,
            gemini_api_key=gemini_api_key,
            embedding_model=embedding_model,
            dimensions=dimensions,
            doc_set=args.doc_set,
        )
        return 0

    logger.info("Loading Markdown docs from %s (doc_set=%s, version=%s)", args.docs_dir, doc_set, doc_version)
    chunks, file_count = load_and_chunk_docs(
        docs_dir=args.docs_dir,
        doc_set=doc_set,
        doc_version=doc_version,
        base_url=base_url,
        target_tokens=args.target_tokens,
        overlap_tokens=args.overlap_tokens,
        max_files=args.max_files,
    )

    avg_tokens = round(sum(c.token_count for c in chunks) / max(len(chunks), 1))
    min_tokens = min(c.token_count for c in chunks)
    max_tokens = max(c.token_count for c in chunks)
    logger.info(
        "Parsed %d files -> %d chunks (tokens: min=%d, avg=%d, max=%d)",
        file_count,
        len(chunks),
        min_tokens,
        avg_tokens,
        max_tokens,
    )

    if args.dry_run:
        print("\n=== Dry Run Summary ===")
        print(f"Files scanned : {file_count}")
        print(f"Chunks created: {len(chunks)}")
        print(f"Token range   : min={min_tokens}, avg={avg_tokens}, max={max_tokens}")
        print("\nSample chunks (up to 3):")
        for i, chunk in enumerate(chunks[:3], start=1):
            preview = chunk.content.replace("\n", " ")[:180]
            print(
                f"  [{i}] {chunk.title} > {chunk.section} "
                f"({chunk.token_count} tok, idx={chunk.chunk_index})\n"
                f"      url: {chunk.url}\n"
                f"      preview: {preview!r}"
            )
        return 0

    if not database_url:
        logger.error("DATABASE_URL is missing. Set it in backend/.env.")
        return 1
    if not gemini_api_key:
        logger.error("GEMINI_API_KEY is missing. Set it in backend/.env.")
        return 1

    import psycopg
    from google import genai
    from pgvector.psycopg import register_vector

    client = genai.Client(api_key=gemini_api_key)

    with psycopg.connect(database_url) as conn:
        register_vector(conn)

        chunks_to_process = chunks
        if not args.force:
            # Filter out unchanged chunks to preserve Gemini free-tier quota
            existing_by_set: dict[str, dict[tuple[str, str, str, int], str]] = {}
            pending: list[DocumentChunk] = []
            for chunk in chunks:
                if chunk.doc_set not in existing_by_set:
                    existing_by_set[chunk.doc_set] = fetch_existing_hashes(conn, chunk.doc_set)
                key = (chunk.doc_set, chunk.url, chunk.section, chunk.chunk_index)
                if existing_by_set[chunk.doc_set].get(key) != chunk.content_hash:
                    pending.append(chunk)

            skipped = len(chunks) - len(pending)
            if skipped:
                logger.info("Skipping %d unchanged chunks (use --force to re-embed all).", skipped)
            chunks_to_process = pending

        if not chunks_to_process:
            logger.info("All chunks are already up to date.")
        else:
            total_batches = math.ceil(len(chunks_to_process) / args.batch_size)
            logger.info(
                "Embedding & upserting %d chunks across %d batch(es) using %s (%d dims)...",
                len(chunks_to_process),
                total_batches,
                embedding_model,
                dimensions,
            )

            for batch_idx, batch in enumerate(batched(chunks_to_process, args.batch_size), start=1):
                texts = [c.embedding_text() for c in batch]
                embeddings = embed_texts_with_retry(
                    client=client,
                    texts=texts,
                    model=embedding_model,
                    dimensions=dimensions,
                    task_type="RETRIEVAL_DOCUMENT",
                )
                upsert_batch(conn, batch, embeddings)
                logger.info("Batch %d/%d committed (%d chunks).", batch_idx, total_batches, len(batch))

                if batch_idx < total_batches and args.delay > 0:
                    time.sleep(args.delay)

    run_verification(
        database_url=database_url,
        query=args.query,
        gemini_api_key=gemini_api_key,
        embedding_model=embedding_model,
        dimensions=dimensions,
        doc_set=args.doc_set,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
