"""20-question retrieval & RAG evaluation: Vector-Only vs Hybrid RRF Search.

Metrics computed per retrieval mode (``vector`` vs ``hybrid``):
- **hit_rate_at_5**: Fraction of questions where >= 1 expected URL is in top-5.
- **mrr_at_5**: Mean Reciprocal Rank (1/rank of first expected URL, 0 if missed).
- **avg_latency_ms** / **median_latency_ms**: Pure Postgres search latency (after
  embedding, warmed up with 1 dummy query so cold pool connect doesn't skew).
- **faithfulness** (Ragas-style LLM judge, 0–1): Are claims in the generated
  answer strictly supported by the retrieved context chunks?
- **context_recall** (Ragas-style LLM judge, 0–1): Do the retrieved context
  chunks contain the facts needed to match the reference answer?

Usage:
    python scripts/evaluate.py
    python scripts/evaluate.py --delay 3.0
    python scripts/evaluate.py --skip-judge    # fast retrieval-only benchmark
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Sequence

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from google.genai import types  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import close_pool  # noqa: E402
from app.llm import build_context_block, generate_grounded_answer  # noqa: E402
from app.retrieval import (  # noqa: E402
    embed_query,
    get_genai_client,
    hybrid_search,
    vector_only_search,
)
from app.schemas import SearchResult  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("evaluate")


def _retry_delay_from_error(err_msg: str, attempt: int, base_delay: float = 3.0) -> float:
    """Honor Gemini server retry hints or fall back to exponential backoff."""
    sleep_for = base_delay * (2 ** (attempt - 1)) + random.uniform(0.0, 1.0)
    for pattern in (
        r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s",
        r"Please retry in\s+(\d+(?:\.\d+)?)s",
    ):
        match = re.search(pattern, err_msg, re.IGNORECASE)
        if match:
            sleep_for = max(sleep_for, float(match.group(1)) + 1.5)
    return sleep_for


def _call_with_retry(fn: Any, label: str, max_retries: int = 5) -> Any:
    """Retry transient rate-limit (429) and network errors gracefully."""
    for attempt in range(1, max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            msg = str(exc)
            retryable = any(
                tok in msg.upper()
                for tok in ("429", "RESOURCE_EXHAUSTED", "RATE", "500", "502", "503", "504", "TIMEOUT")
            )
            if not retryable or attempt == max_retries:
                raise
            delay = _retry_delay_from_error(msg, attempt)
            logger.warning("%s failed (attempt %d/%d) — sleeping %.1fs", label, attempt, max_retries, delay)
            time.sleep(delay)
    raise RuntimeError("Unreachable retry state")


def normalize_url(url: str) -> str:
    """Normalize trailing slashes for reliable URL matching."""
    return url.strip().rstrip("/").lower()


def compute_rank(results: Sequence[SearchResult], expected_urls: Sequence[str]) -> int | None:
    """Return 1-indexed rank of the first matching expected URL, or None if missed."""
    targets = {normalize_url(u) for u in expected_urls}
    for rank, item in enumerate(results, start=1):
        if normalize_url(item.url) in targets:
            return rank
    return None


def judge_rag_metrics(
    question: str,
    reference_answer: str,
    generated_answer: str,
    chunks: Sequence[SearchResult],
) -> tuple[float, float]:
    """Score faithfulness & context recall (0.0–1.0) using Gemini as an impartial judge."""
    settings = get_settings()
    client = get_genai_client()
    context_text = build_context_block(chunks)

    prompt = f"""Evaluate this RAG output strictly using the provided context.
Return a JSON object with exactly two float fields between 0.0 and 1.0:
- "faithfulness": Fraction of claims in <answer> that are directly supported by <context>.
  (Return 0.0 if <answer> says "Not found in the indexed docs." when <context> actually contains the answer, or if it hallucinates unsupported claims.)
- "context_recall": Fraction of key facts in <reference_answer> that appear anywhere inside <context>.

{context_text}

<question>
{question}
</question>

<reference_answer>
{reference_answer}
</reference_answer>

<answer>
{generated_answer}
</answer>

Respond ONLY with JSON: {{"faithfulness": <0.0-1.0>, "context_recall": <0.0-1.0>}}"""

    def _run() -> tuple[float, float]:
        resp = client.models.generate_content(
            model=settings.llm_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.0,
                max_output_tokens=128,
                response_mime_type="application/json",
            ),
        )
        raw = (resp.text or "{}").strip()
        parsed = json.loads(raw)
        faith = max(0.0, min(1.0, float(parsed.get("faithfulness", 0.0))))
        recall = max(0.0, min(1.0, float(parsed.get("context_recall", 0.0))))
        return round(faith, 4), round(recall, 4)

    return _call_with_retry(_run, label="llm_judge")


def _summarize_mode(rows: Sequence[dict[str, Any]], mode: Literal["vector", "hybrid"]) -> dict[str, Any]:
    """Aggregate summary statistics for one retrieval mode."""
    n = len(rows)
    if n == 0:
        return {}

    hits = sum(1 for r in rows if r[mode]["hit"])
    mrr_values = [r[mode]["rr"] for r in rows]
    latencies = [r[mode]["latency_ms"] for r in rows]
    faith_values = [r[mode]["faithfulness"] for r in rows if r[mode]["faithfulness"] is not None]
    recall_values = [r[mode]["context_recall"] for r in rows if r[mode]["context_recall"] is not None]

    sorted_lat = sorted(latencies)
    p95_idx = min(len(sorted_lat) - 1, int(round(0.95 * (len(sorted_lat) - 1))))

    return {
        "hit_rate_at_5": round(hits / n, 4),
        "hits": hits,
        "total": n,
        "mrr_at_5": round(sum(mrr_values) / n, 4),
        "avg_latency_ms": round(statistics.mean(latencies), 1),
        "median_latency_ms": round(statistics.median(latencies), 1),
        "p95_latency_ms": round(sorted_lat[p95_idx], 1),
        "avg_faithfulness": round(statistics.mean(faith_values), 4) if faith_values else None,
        "avg_context_recall": round(statistics.mean(recall_values), 4) if recall_values else None,
    }


def evaluate_all(
    questions_path: Path,
    output_path: Path,
    top_k: int = 5,
    delay_seconds: float = 2.5,
    skip_judge: bool = False,
) -> dict[str, Any]:
    """Run all evaluation questions for both retrieval modes and write JSON results."""
    settings = get_settings()
    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    if not isinstance(questions, list) or not questions:
        raise ValueError(f"No evaluation questions found in {questions_path}")

    # Warm up the PostgreSQL connection pool before timing queries
    logger.info("Warming up database connection pool...")
    warmup_vec = _call_with_retry(lambda: embed_query("FastAPI"), label="warmup_embed")
    hybrid_search("FastAPI", top_k=1, query_embedding=warmup_vec)

    per_question: list[dict[str, Any]] = []

    for idx, item in enumerate(questions, start=1):
        qid = item["id"]
        question = item["question"]
        category = item.get("category", "general")
        expected_urls = item["expected_urls"]
        reference_answer = item["reference_answer"]

        logger.info("[%d/%d] %s — %s", idx, len(questions), qid, question)

        # Reuse ONE embedding per question across both modes (saves 50% API quota)
        query_vec = _call_with_retry(lambda q=question: embed_query(q), label=f"embed_{qid}")

        mode_results: dict[str, dict[str, Any]] = {}

        for mode in ("vector", "hybrid"):
            start = time.perf_counter()
            if mode == "vector":
                chunks = vector_only_search(
                    question, top_k=top_k, query_embedding=query_vec
                )
            else:
                chunks = hybrid_search(
                    question, top_k=top_k, query_embedding=query_vec
                )
            latency_ms = round((time.perf_counter() - start) * 1000, 1)

            rank = compute_rank(chunks, expected_urls)
            hit = rank is not None
            rr = round(1.0 / rank, 4) if rank is not None else 0.0
            top_score = round(max((c.cosine_similarity for c in chunks), default=0.0), 4)

            faithfulness: float | None = None
            context_recall: float | None = None

            if not skip_judge:
                answer = _call_with_retry(
                    lambda q=question, ch=chunks: generate_grounded_answer(q, ch),
                    label=f"gen_{qid}_{mode}",
                )
                faithfulness, context_recall = judge_rag_metrics(
                    question=question,
                    reference_answer=reference_answer,
                    generated_answer=answer,
                    chunks=chunks,
                )
                if delay_seconds > 0:
                    time.sleep(delay_seconds)

            mode_results[mode] = {
                "hit": hit,
                "rank": rank,
                "rr": rr,
                "latency_ms": latency_ms,
                "top_cosine": top_score,
                "top_urls": [c.url for c in chunks],
                "faithfulness": faithfulness,
                "context_recall": context_recall,
            }

        # Determine winner on ranking (MRR), then tie-break on faithfulness
        vec_rr = mode_results["vector"]["rr"]
        hyb_rr = mode_results["hybrid"]["rr"]
        if hyb_rr > vec_rr:
            winner = "hybrid"
        elif vec_rr > hyb_rr:
            winner = "vector"
        else:
            winner = "tie"

        per_question.append(
            {
                "id": qid,
                "category": category,
                "question": question,
                "expected_urls": expected_urls,
                "winner": winner,
                "vector": mode_results["vector"],
                "hybrid": mode_results["hybrid"],
            }
        )

        logger.info(
            "   vector: rank=%s (%.0fms) | hybrid: rank=%s (%.0fms) | winner=%s",
            mode_results["vector"]["rank"],
            mode_results["vector"]["latency_ms"],
            mode_results["hybrid"]["rank"],
            mode_results["hybrid"]["latency_ms"],
            winner,
        )

        if skip_judge and delay_seconds > 0 and idx < len(questions):
            time.sleep(delay_seconds)

    vector_summary = _summarize_mode(per_question, "vector")
    hybrid_summary = _summarize_mode(per_question, "hybrid")

    def _delta(key: str) -> float | None:
        v = vector_summary.get(key)
        h = hybrid_summary.get(key)
        if v is None or h is None:
            return None
        return round(h - v, 4)

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "doc_set": settings.doc_set,
        "doc_version": settings.doc_version,
        "embedding_model": settings.embedding_model,
        "llm_model": settings.groq_model if settings.llm_provider == "groq" else settings.llm_model,
        "top_k": top_k,
        "judge_enabled": not skip_judge,
        "total_questions": len(per_question),
        "summary": {
            "vector": vector_summary,
            "hybrid": hybrid_summary,
            "delta_hybrid_minus_vector": {
                "hit_rate_at_5": _delta("hit_rate_at_5"),
                "mrr_at_5": _delta("mrr_at_5"),
                "avg_latency_ms": _delta("avg_latency_ms"),
                "avg_faithfulness": _delta("avg_faithfulness"),
                "avg_context_recall": _delta("avg_context_recall"),
            },
            "wins": {
                "hybrid": sum(1 for r in per_question if r["winner"] == "hybrid"),
                "vector": sum(1 for r in per_question if r["winner"] == "vector"),
                "tie": sum(1 for r in per_question if r["winner"] == "tie"),
            },
        },
        "questions": per_question,
    }

    output_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Saved evaluation report to %s", output_path)
    return output


def print_summary_table(results: dict[str, Any]) -> None:
    """Print a crisp CLI scorecard comparing Vector vs Hybrid."""
    v = results["summary"]["vector"]
    h = results["summary"]["hybrid"]
    wins = results["summary"]["wins"]

    def fmt_pct(val: float | None) -> str:
        return "n/a" if val is None else f"{val * 100:.1f}%"

    print("\n=== Vector vs Hybrid RRF Evaluation Summary ===")
    print(f"Questions evaluated : {results['total_questions']} (top_k={results['top_k']})")
    print(f"Hit-Rate@5          : Vector {fmt_pct(v['hit_rate_at_5'])} | Hybrid {fmt_pct(h['hit_rate_at_5'])}")
    print(f"MRR@5               : Vector {v['mrr_at_5']:.3f} | Hybrid {h['mrr_at_5']:.3f}")
    print(f"Avg Retrieval (ms)  : Vector {v['avg_latency_ms']:.1f}ms | Hybrid {h['avg_latency_ms']:.1f}ms")
    if results["judge_enabled"]:
        print(f"Faithfulness        : Vector {fmt_pct(v['avg_faithfulness'])} | Hybrid {fmt_pct(h['avg_faithfulness'])}")
        print(f"Context Recall      : Vector {fmt_pct(v['avg_context_recall'])} | Hybrid {fmt_pct(h['avg_context_recall'])}")
    print(f"Rank Wins           : Hybrid={wins['hybrid']} | Vector={wins['vector']} | Tie={wins['tie']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Vector vs Hybrid RRF retrieval on 20 FastAPI questions.")
    parser.add_argument(
        "--questions",
        type=Path,
        default=BACKEND_DIR / "eval_questions.json",
        help="Path to evaluation questions JSON.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BACKEND_DIR / "eval_results.json",
        help="Output JSON path consumed by /api/evals and /evals page.",
    )
    parser.add_argument("--top-k", type=int, default=5, help="Top-K chunks to evaluate (default: 5).")
    parser.add_argument(
        "--delay",
        type=float,
        default=3.0,
        help="Delay in seconds between LLM calls for free-tier limits (default: 3.0).",
    )
    parser.add_argument(
        "--skip-judge",
        action="store_true",
        help="Skip LLM generation & Ragas-style scoring (retrieval metrics only).",
    )
    args = parser.parse_args()

    try:
        results = evaluate_all(
            questions_path=args.questions,
            output_path=args.output,
            top_k=args.top_k,
            delay_seconds=args.delay,
            skip_judge=args.skip_judge,
        )
        print_summary_table(results)
        return 0
    finally:
        close_pool()


if __name__ == "__main__":
    sys.exit(main())
