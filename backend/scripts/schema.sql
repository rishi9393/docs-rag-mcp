-- =============================================================================
-- Technical Docs RAG Assistant — PostgreSQL + pgvector Schema
-- Target: Supabase PostgreSQL (free tier) or any PostgreSQL 15+ with pgvector
-- =============================================================================

-- 1. Enable pgvector for dense vector storage and similarity search
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Main document chunks table
-- Using 768 dimensions with gemini-embedding-001 (Matryoshka Representation
-- Learning truncation):
--   - Stays well under pgvector's 2,000-dimension HNSW index limit
--   - Uses 4x less storage than 3072-dim vectors (ideal for Supabase free tier)
CREATE TABLE IF NOT EXISTS documents (
    id              BIGSERIAL PRIMARY KEY,
    doc_set         TEXT NOT NULL,                          -- e.g. 'fastapi', 'nextjs'
    doc_version     TEXT NOT NULL DEFAULT 'latest',         -- e.g. '0.115.x', 'v15'
    title           TEXT NOT NULL,                          -- Document H1 or frontmatter title
    section         TEXT NOT NULL DEFAULT 'Overview',       -- Heading breadcrumb, e.g. 'Security > OAuth2'
    url             TEXT NOT NULL,                          -- Canonical source documentation URL
    chunk_index     INTEGER NOT NULL DEFAULT 0,             -- Order of chunk within the section
    content         TEXT NOT NULL,                          -- Raw Markdown chunk text
    token_count     INTEGER NOT NULL DEFAULT 0,             -- Estimated token count (~4 chars/token)
    content_hash    TEXT NOT NULL,                          -- SHA-256 hash for idempotent ingestion
    -- Weighted full-text search vector generated automatically on INSERT/UPDATE.
    -- Weights: A (highest) = title, B = section heading, C = body content.
    fts             TSVECTOR GENERATED ALWAYS AS (
                        setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
                        setweight(to_tsvector('english', coalesce(section, '')), 'B') ||
                        setweight(to_tsvector('english', coalesce(content, '')), 'C')
                    ) STORED,
    embedding       VECTOR(768) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Ensures re-running ingest.py updates existing chunks instead of duplicating
    CONSTRAINT uq_documents_source_chunk UNIQUE (doc_set, url, section, chunk_index)
);

-- 3. Auto-update updated_at timestamp on row modification
CREATE OR REPLACE FUNCTION set_documents_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_documents_updated_at ON documents;
CREATE TRIGGER trg_documents_updated_at
    BEFORE UPDATE ON documents
    FOR EACH ROW
    EXECUTE FUNCTION set_documents_updated_at();

-- 4. Indexes
-- GIN index accelerates PostgreSQL full-text search (@@ operator)
CREATE INDEX IF NOT EXISTS idx_documents_fts
    ON documents USING GIN (fts);

-- HNSW index accelerates approximate cosine similarity search (<=> operator).
-- m = 16, ef_construction = 64 are balanced defaults for <100k doc chunks.
CREATE INDEX IF NOT EXISTS idx_documents_embedding_hnsw
    ON documents USING HNSW (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- B-tree indexes for filtering by doc_set and listing unique source documents
CREATE INDEX IF NOT EXISTS idx_documents_doc_set
    ON documents (doc_set);

CREATE INDEX IF NOT EXISTS idx_documents_doc_set_url
    ON documents (doc_set, url);

-- 5. Reciprocal Rank Fusion (RRF) Hybrid Search RPC
-- Combines lexical full-text search and dense cosine vector search.
-- Formula: score(d) = w_fts / (rrf_k + rank_fts(d)) + w_vec / (rrf_k + rank_vec(d))
-- rrf_k = 60 is the standard constant from Cormack et al. (2009), which
-- dampens the advantage of very high single-retriever ranks and requires no
-- fragile score-scale normalization between ts_rank_cd and cosine similarity.
CREATE OR REPLACE FUNCTION hybrid_search(
    query_text          TEXT,
    query_embedding     VECTOR(768),
    match_count         INT DEFAULT 5,
    rrf_k               INT DEFAULT 60,
    filter_doc_set      TEXT DEFAULT NULL,
    full_text_weight    DOUBLE PRECISION DEFAULT 1.0,
    semantic_weight     DOUBLE PRECISION DEFAULT 1.0
)
RETURNS TABLE (
    id                  BIGINT,
    doc_set             TEXT,
    doc_version         TEXT,
    title               TEXT,
    section             TEXT,
    url                 TEXT,
    chunk_index         INT,
    content             TEXT,
    token_count         INT,
    fts_rank            INT,
    vec_rank            INT,
    cosine_similarity   DOUBLE PRECISION,
    rrf_score           DOUBLE PRECISION
)
LANGUAGE sql
STABLE
AS $$
    WITH candidate_pool AS (
        SELECT LEAST(GREATEST(match_count * 4, 20), 100) AS limit_n
    ),
    parsed_query AS (
        SELECT websearch_to_tsquery('english', query_text) AS tsq
    ),
    -- Branch 1: Lexical full-text search ranked by cover density (ts_rank_cd)
    full_text AS (
        SELECT
            d.id,
            ROW_NUMBER() OVER (
                ORDER BY ts_rank_cd(d.fts, pq.tsq) DESC, d.id ASC
            )::INT AS rank_ix
        FROM documents d
        CROSS JOIN parsed_query pq
        CROSS JOIN candidate_pool cp
        WHERE
            numnode(pq.tsq) > 0
            AND d.fts @@ pq.tsq
            AND (filter_doc_set IS NULL OR d.doc_set = filter_doc_set)
        ORDER BY ts_rank_cd(d.fts, pq.tsq) DESC, d.id ASC
        LIMIT (SELECT limit_n FROM candidate_pool)
    ),
    -- Branch 2: Dense semantic search ranked by cosine distance (<=>)
    semantic AS (
        SELECT
            d.id,
            (1.0 - (d.embedding <=> query_embedding))::DOUBLE PRECISION AS cos_sim,
            ROW_NUMBER() OVER (
                ORDER BY d.embedding <=> query_embedding ASC, d.id ASC
            )::INT AS rank_ix
        FROM documents d
        CROSS JOIN candidate_pool cp
        WHERE
            filter_doc_set IS NULL OR d.doc_set = filter_doc_set
        ORDER BY d.embedding <=> query_embedding ASC, d.id ASC
        LIMIT (SELECT limit_n FROM candidate_pool)
    ),
    -- Fuse both ranked candidate lists via FULL OUTER JOIN + RRF
    fused AS (
        SELECT
            COALESCE(ft.id, s.id) AS doc_id,
            ft.rank_ix AS fts_rank,
            s.rank_ix AS vec_rank,
            COALESCE(
                s.cos_sim,
                1.0 - ((SELECT d2.embedding FROM documents d2 WHERE d2.id = ft.id) <=> query_embedding)
            )::DOUBLE PRECISION AS cosine_similarity,
            (
                COALESCE(full_text_weight / (rrf_k + ft.rank_ix), 0.0) +
                COALESCE(semantic_weight / (rrf_k + s.rank_ix), 0.0)
            )::DOUBLE PRECISION AS rrf_score
        FROM full_text ft
        FULL OUTER JOIN semantic s ON ft.id = s.id
    )
    SELECT
        d.id,
        d.doc_set,
        d.doc_version,
        d.title,
        d.section,
        d.url,
        d.chunk_index,
        d.content,
        d.token_count,
        f.fts_rank,
        f.vec_rank,
        f.cosine_similarity,
        f.rrf_score
    FROM fused f
    JOIN documents d ON d.id = f.doc_id
    ORDER BY f.rrf_score DESC, f.cosine_similarity DESC
    LIMIT match_count;
$$;

-- 6. Vector-Only Search RPC (baseline for Section 2 & Section 4 evaluations)
CREATE OR REPLACE FUNCTION vector_search(
    query_embedding     VECTOR(768),
    match_count         INT DEFAULT 5,
    filter_doc_set      TEXT DEFAULT NULL
)
RETURNS TABLE (
    id                  BIGINT,
    doc_set             TEXT,
    doc_version         TEXT,
    title               TEXT,
    section             TEXT,
    url                 TEXT,
    chunk_index         INT,
    content             TEXT,
    token_count         INT,
    cosine_similarity   DOUBLE PRECISION
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        d.id,
        d.doc_set,
        d.doc_version,
        d.title,
        d.section,
        d.url,
        d.chunk_index,
        d.content,
        d.token_count,
        (1.0 - (d.embedding <=> query_embedding))::DOUBLE PRECISION AS cosine_similarity
    FROM documents d
    WHERE
        filter_doc_set IS NULL OR d.doc_set = filter_doc_set
    ORDER BY d.embedding <=> query_embedding ASC, d.id ASC
    LIMIT match_count;
$$;

-- 7. Row Level Security (Supabase best practice)
-- Our backend connects using DATABASE_URL (postgres role, bypasses RLS) or a
-- server-side service role. Enabling RLS prevents accidental public writes
-- through Supabase's auto-generated PostgREST API.
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Allow read-only access to documents" ON documents;
CREATE POLICY "Allow read-only access to documents"
    ON documents
    FOR SELECT
    TO anon, authenticated
    USING (true);

-- =============================================================================
-- Quick verification queries (run manually in psql or Supabase SQL Editor):
--   SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';
--   SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'documents';
--   SELECT doc_set, doc_version, COUNT(*) AS chunks, COUNT(DISTINCT url) AS docs
--     FROM documents GROUP BY doc_set, doc_version;
-- =============================================================================
