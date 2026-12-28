# DocProof RAG — Technical Docs Assistant with Citations, Evals & MCP Server

<p align="center">
  <strong>A production-style Hybrid RAG assistant over official FastAPI documentation</strong><br />
  Real-time SSE streaming · Inline verifiable citations · 20-question evaluation dashboard · MCP Server (SDK v2)
</p>

<p align="center">
  <a href="https://docs-rag-mcp.vercel.app"><img src="https://img.shields.io/badge/Live%20Demo-Vercel-007F73?style=for-the-badge&logo=vercel&logoColor=white" alt="Live Demo on Vercel" /></a>
  <a href="https://docs-rag-mcp.vercel.app/evals"><img src="https://img.shields.io/badge/Eval%20Scorecard-%2Fevals-15171A?style=for-the-badge" alt="Eval Scorecard" /></a>
  <a href="https://docs-rag-backend.onrender.com/docs"><img src="https://img.shields.io/badge/API%20Docs-FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI Docs" /></a>
  <a href="https://github.com/rishi9393/docs-rag-mcp"><img src="https://img.shields.io/badge/MCP-SDK%20v2-4A515D?style=for-the-badge" alt="MCP SDK v2" /></a>
</p>

---

## Live Links

| Resource | URL |
|---|---|
| **Web App (Chat UI)** | https://docs-rag-mcp.vercel.app |
| **Evaluation Scorecard** | https://docs-rag-mcp.vercel.app/evals |
| **Backend Health Check** | https://docs-rag-backend.onrender.com/api/health |
| **Interactive Swagger API** | https://docs-rag-backend.onrender.com/docs |

> **Note (Free Tier):** The Render backend spins down after inactivity; the very first request after idle may take ~30–50 seconds to wake up.

---

## Screenshots

### 1. Zero-Login Chat Landing Page
Warm editorial UI backed by live PostgreSQL corpus metadata (**52 pages / 535 chunks**), clickable starter prompts, searchable source sidebar, and a live **Hybrid RRF vs Vector Only** toggle.

![DocProof RAG Home Page](docs/screenshots/home.png)

### 2. Streaming Grounded Answer with Verifiable Citations
Real-time SSE streaming from `gemini-3.5-flash-lite` with inline Markdown citations, syntax-highlighted code blocks, clickable source chips showing cosine match %, and retrieval/latency telemetry (`678ms` DB search).

![Streaming Answer and Citation Chips](docs/screenshots/chat-citations.png)

### 3. Vector Only vs Hybrid RRF Evaluation Scorecard (`/evals`)
Side-by-side benchmark across **20 FastAPI technical questions** displaying Hit-Rate@5, MRR@5, Faithfulness, Context Recall, retrieval latency, comparison bars, and a filterable per-question breakdown.

![Evaluation Scorecard Page](docs/screenshots/evals.png)

---

## Problem Statement

Developers asking LLMs framework-specific questions routinely hit two failure modes:

1. **Hallucinated APIs & missing proof** — general-purpose models invent outdated parameters or fail to link which official page backs each claim.
2. **Exact-identifier blind spots in naive Vector RAG** — dense embeddings alone can rank conceptual overview pages above exact symbol references like `OAuth2PasswordBearer` or `CORSMiddleware`.

**DocProof RAG** solves both by:
- Combining PostgreSQL full-text search (**GIN**) and `pgvector` cosine similarity (**HNSW**) via **Reciprocal Rank Fusion (RRF)**.
- Enforcing a calibrated similarity threshold (**`0.60`**) that short-circuits off-topic queries straight to **`"Not found in the indexed docs."`** with zero LLM tokens spent.
- Measuring retrieval and grounding quality with an automated **20-question LLM-as-judge evaluation suite**.
- Reusing the exact same `hybrid_search()` layer inside an **MCP Server (SDK v2)** for Cursor and Claude Desktop.

---

## Key Features

- **Heading-Aware Markdown Ingestion** (`backend/scripts/ingest.py`) — splits 52 official FastAPI Markdown docs into **535 chunks** (~500-token target with overlap), keeps fenced code blocks intact, strips MkDocs `{ #anchor }` noise, preserves canonical doc URLs, embeds with `gemini-embedding-001` (Matryoshka truncated to 768 dims + L2-normalized), and upserts idempotently via SHA-256 `content_hash`.
- **Hybrid RRF Search in PostgreSQL** (`backend/scripts/schema.sql`) — weighted generated `tsvector` (title `A`, section `B`, content `C`) with GIN index + 768-d `pgvector` HNSW cosine index + SQL `hybrid_search()` & `vector_search()` RPCs.
- **Strictly Grounded Streaming API** (`backend/app/`) — FastAPI SSE streaming (`sources` → `delta` → `done`), XML-delimited `<context>` prompt-injection defense, mandatory `[Title](url)` inline citations, Gemini default + optional Groq free-tier provider, and sliding-window per-IP rate limiting (`429` + `Retry-After`).
- **Zero-Friction Next.js Frontend** (`frontend/`) — no login required, streaming Markdown with syntax highlighting + Copy button, clickable citation chips, live `Hybrid RRF` / `Vector Only` switcher, searchable indexed docs sidebar, mobile drawer, and clean loading / rate-limit / `"Not found"` states.
- **Automated 20-Question Evaluation** (`backend/scripts/evaluate.py`) — benchmarks Vector vs Hybrid on Hit-Rate@5, MRR@5, DB latency, and Ragas-style Faithfulness & Context Recall (reusing one embedding per question to save quota), rendered live at `/evals`.
- **MCP Server Wrapper (SDK v2)** (`backend/mcp_server.py`) — uses `from mcp.server import MCPServer` (STDIO transport, logs strictly to `stderr` with zero `print()` calls) exposing `search_docs`, `get_section`, and `list_sources`.

---

## Architecture

```mermaid
flowchart LR
    subgraph Ingest["1. Offline Ingestion"]
        MD["52 FastAPI\nMarkdown Docs"] --> Chunk["ingest.py\nHeading Chunker"]
        Chunk --> Emb["gemini-embedding-001\n(768-d, L2-normalized)"]
        Emb --> PG[("Supabase PostgreSQL\npgvector HNSW + FTS GIN")]
    end

    subgraph Runtime["2. Shared Retrieval & Serving"]
        User["Next.js 15 App Router\n(Vercel)"] -->|"POST /api/chat (SSE)"| API["FastAPI Backend\n(Render Docker)"]
        API --> Ret["app/retrieval.py\nhybrid_search() / vector_only_search()"]
        IDE["Cursor / Claude Desktop"] -->|"STDIO JSON-RPC"| MCP["mcp_server.py\n(MCP SDK v2)"]
        MCP --> Ret
        Ret -->|"RRF RPC (k=60)"| PG
        API --> LLM["Gemini 3.5 Flash-Lite\n(or Groq free tier)"]
    end

    subgraph Eval["3. Evaluation Loop"]
        EQ["eval_questions.json\n(20 Q&A pairs)"] --> EV["scripts/evaluate.py\nLLM-as-Judge"]
        EV --> Ret
        EV --> ER["eval_results.json"]
        ER --> API
        API -->|"GET /api/evals"| User
    end
```

---

## Repository Structure

```text
docs-rag-mcp/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI app, CORS, rate limiting, SSE /api/chat
│   │   ├── config.py          # Pydantic Settings env config
│   │   ├── db.py              # psycopg_pool + pgvector connection helper
│   │   ├── retrieval.py       # Shared hybrid_search(), vector_only_search(), get_section(), list_sources()
│   │   ├── llm.py             # Grounded prompt + streaming Gemini / Groq wrapper
│   │   └── schemas.py         # Request/response Pydantic v2 models
│   ├── scripts/
│   │   ├── schema.sql         # pgvector + tsvector table, HNSW/GIN indexes, RRF RPC
│   │   ├── ingest.py          # Heading-aware Markdown chunker, batch embedder, idempotent upsert
│   │   └── evaluate.py        # 20-question Vector vs Hybrid RRF benchmark + LLM judge
│   ├── data/docs/             # 52 official FastAPI tutorial Markdown docs
│   ├── mcp_server.py          # MCP SDK v2 server (search_docs, get_section, list_sources)
│   ├── eval_questions.json    # 20 technical questions + expected URLs + reference answers
│   ├── eval_results.json      # Saved benchmark metrics served by GET /api/evals
│   ├── Dockerfile             # Non-root Python 3.12-slim container for Render
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/app/
│   │   ├── page.tsx           # Zero-login chat UI + streaming + citations
│   │   ├── evals/page.tsx     # Vector vs Hybrid scorecard dashboard
│   │   ├── layout.tsx         # Fonts & metadata
│   │   └── globals.css        # Editorial theme tokens & syntax-highlight styles
│   ├── src/components/        # DocsSidebar, MessageBubble, CitationChip, SamplePrompts
│   └── src/lib/               # Typed API client & SSE stream parser
├── docs/screenshots/          # Live production screenshots used in this README
├── render.yaml                # Render Docker blueprint (free tier)
└── README.md
```

---

## Tech Stack (Free-Tier Friendly)

| Layer | Stack |
|---|---|
| **Database & Search** | Supabase PostgreSQL + `pgvector` (HNSW cosine) + generated `tsvector` (GIN) + RRF SQL RPC |
| **Embeddings** | Google GenAI (`gemini-embedding-001`, 768 dims, L2-normalized) |
| **LLM Generation** | `gemini-3.5-flash-lite` (default) or optional Groq (`llama-3.3-70b-versatile`) |
| **Backend API** | FastAPI, Uvicorn, `psycopg_pool`, Server-Sent Events (SSE), in-memory per-IP rate limiter |
| **Frontend UI** | Next.js 15 App Router, TypeScript, Tailwind CSS, `react-markdown`, `rehype-highlight` |
| **Evaluation** | Custom 20-question benchmark + Gemini structured JSON judge |
| **MCP Server** | `mcp[cli]>=2.0.0` (`from mcp.server import MCPServer`, STDIO transport) |
| **Deployment** | Render (Docker backend) + Vercel (Next.js frontend) + Supabase (PostgreSQL) |

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/health` | Checks PostgreSQL connectivity, active LLM/embedding models, and indexed chunk count |
| `GET` | `/api/sources` | Returns indexed doc set, version, totals, and all 52 source URLs |
| `GET` | `/api/evals` | Serves saved Vector vs Hybrid evaluation metrics (`backend/eval_results.json`) |
| `POST` | `/api/chat` | SSE stream (`sources` → `delta` → `done`) with `mode: "hybrid" \| "vector"` and per-IP rate limit |

---

## Evaluation Results (Vector Only vs Hybrid RRF)

Measured live across **20 FastAPI technical questions** (`top_k=5`, 52 docs / 535 chunks) using [`backend/scripts/evaluate.py`](backend/scripts/evaluate.py) and displayed live on [`/evals`](https://docs-rag-mcp.vercel.app/evals):

| Metric | Vector Only | Hybrid RRF | Delta (H − V) |
|---|---:|---:|---:|
| **Hit-Rate@5** | **100.0%** (20/20) | **100.0%** (20/20) | `0.0%` |
| **MRR@5** | **1.000** | **1.000** | `0.000` |
| **Faithfulness** *(LLM judge)* | **100.0%** | **95.0%** | `−5.0%` |
| **Context Recall** *(LLM judge)* | **80.5%** | **80.5%** | `0.0%` |
| **Median Retrieval Latency** *(DB only)* | **637.0 ms** | **702.2 ms** | `+65.2 ms` |
| **Avg Retrieval Latency** *(DB only)* | **1811.9 ms** | **2139.0 ms** | `+327.1 ms` |

**Honest engineering takeaways:**
- On a focused 52-page corpus with distinct titles, dense embeddings already reached **100% page-level Hit-Rate@5** — the real differentiation appeared at the **chunk level** (`Context Recall`):
  - **`q20`** (FastAPI → MCP server): Hybrid boosted recall from **`0.0 → 1.0`**.
  - **`q18`** (`StaticFiles`): Hybrid improved recall from **`0.5 → 0.8`**.
  - **`q16`** (JWT bearer auth): Hybrid dropped to `0.0` faithfulness/recall because FastAPI's raw Markdown docs reference external Python snippets via `{* ../../docs_src/... *}` macros rather than inlining code.
- Adding GIN full-text search + RRF fusion over remote Supabase added only **+65 ms** median DB latency.

---

## MCP Server Setup (Cursor / Claude Desktop)

[`backend/mcp_server.py`](backend/mcp_server.py) implements **MCP SDK v2** (`from mcp.server import MCPServer`), logs strictly to `stderr`, and exposes 3 tools reusing `app/retrieval.py`:

- `search_docs(query: str, top_k: int = 5)` — RRF hybrid search returning ranked chunks, scores, and URLs
- `get_section(doc_id: int)` — full chunk Markdown & citation metadata
- `list_sources()` — indexed doc set, version, counts, and source URLs

Add to **Cursor** (`.cursor/mcp.json` or `~/.cursor/mcp.json`) or **Claude Desktop** (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "docs-rag-mcp": {
      "command": "/ABSOLUTE/PATH/TO/backend/.venv/Scripts/python.exe",
      "args": ["/ABSOLUTE/PATH/TO/backend/mcp_server.py"]
    }
  }
}
```

Test interactively with **MCP Inspector**:

```bash
# With uv:
uv run mcp dev backend/mcp_server.py

# Without uv (using npx + venv Python):
npx @modelcontextprotocol/inspector backend/.venv/Scripts/python.exe backend/mcp_server.py
```

---

## Local Quickstart

```bash
# 1. Database: paste backend/scripts/schema.sql into Supabase SQL Editor and run

# 2. Backend
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env             # Fill in DATABASE_URL (Session Pooler) and GEMINI_API_KEY
python scripts/ingest.py --docs-dir data/docs --query "How does OAuth2PasswordBearer work?"
uvicorn app.main:app --reload --port 8000

# 3. Frontend (new terminal)
cd frontend
cp .env.example .env.local
npm install
npm run dev                      # Open http://localhost:3000 and /evals
```

Re-run evaluation anytime:
```bash
python backend/scripts/evaluate.py --delay 2.5     # Full run with LLM judge
python backend/scripts/evaluate.py --skip-judge    # Fast retrieval-only benchmark
```

---

## Future Improvements

- **Inline FastAPI `docs_src/*.py` examples** during ingestion (currently 267/535 chunks contain `{* ../../docs_src/... *}` include macros) to lift Context Recall and code-example completeness.
- **Chunk-level evaluation set** (plus harder multi-doc & negative unanswerable queries) to better separate Hybrid RRF vs Vector-only retrieval.
- **Multi-doc-set support** (add Pydantic, SQLModel, or Next.js docs alongside FastAPI using the existing `doc_set` filter).
- **Redis-backed rate limiting** when scaling beyond a single Render instance.
