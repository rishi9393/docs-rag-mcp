"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  BarChart3,
  CheckCircle2,
  Clock,
  ExternalLink,
  Minus,
  ShieldCheck,
  Sparkles,
  Target,
  Trophy,
  XCircle,
} from "lucide-react";
import { fetchEvals, isSafeHttpUrl } from "@/lib/api";
import type { EvalResults } from "@/lib/types";

function fmtPct(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${(value * 100).toFixed(1)}%`;
}

function fmtDeltaPct(value: number | null | undefined): { label: string; tone: "pos" | "neg" | "flat" } {
  if (value == null || Math.abs(value) < 0.0005) {
    return { label: "0.0%", tone: "flat" };
  }
  const pct = (value * 100).toFixed(1);
  return value > 0
    ? { label: `+${pct}%`, tone: "pos" }
    : { label: `${pct}%`, tone: "neg" };
}

function fmtDeltaNum(value: number | null | undefined, digits = 3): { label: string; tone: "pos" | "neg" | "flat" } {
  if (value == null || Math.abs(value) < 0.0005) {
    return { label: "0", tone: "flat" };
  }
  return value > 0
    ? { label: `+${value.toFixed(digits)}`, tone: "pos" }
    : { label: value.toFixed(digits), tone: "neg" };
}

function DeltaBadge({ label, tone }: { label: string; tone: "pos" | "neg" | "flat" }) {
  const styles =
    tone === "pos"
      ? "bg-accent-soft text-accent-ink border-accent/25"
      : tone === "neg"
        ? "bg-[#FEF2F2] text-[#B42318] border-[#F5C2C0]"
        : "bg-parchment text-ink-muted border-hairline";
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-semibold ${styles}`}>
      {label}
    </span>
  );
}

function ComparisonBar({
  label,
  vectorVal,
  hybridVal,
  format,
  maxOverride,
}: {
  label: string;
  vectorVal: number | null;
  hybridVal: number | null;
  format: (v: number | null) => string;
  maxOverride?: number;
}) {
  const maxVal = maxOverride ?? Math.max(vectorVal ?? 0, hybridVal ?? 0, 1);
  const vecWidth = vectorVal == null ? 0 : Math.min(100, (vectorVal / maxVal) * 100);
  const hybWidth = hybridVal == null ? 0 : Math.min(100, (hybridVal / maxVal) * 100);

  return (
    <div className="space-y-2 rounded-xl border border-hairline bg-surface p-4">
      <p className="font-display text-sm font-semibold text-ink">{label}</p>
      <div className="space-y-2.5 pt-1">
        <div>
          <div className="mb-1 flex justify-between font-mono text-[11px]">
            <span className="text-ink-muted">Vector Only</span>
            <span className="font-semibold text-ink-secondary">{format(vectorVal)}</span>
          </div>
          <div className="h-2.5 w-full overflow-hidden rounded-full bg-parchment">
            <div
              className="h-full rounded-full bg-ink-secondary/60 transition-all duration-700"
              style={{ width: `${vecWidth}%` }}
            />
          </div>
        </div>
        <div>
          <div className="mb-1 flex justify-between font-mono text-[11px]">
            <span className="font-medium text-accent-ink">Hybrid RRF</span>
            <span className="font-semibold text-accent-ink">{format(hybridVal)}</span>
          </div>
          <div className="h-2.5 w-full overflow-hidden rounded-full bg-accent-soft">
            <div
              className="h-full rounded-full bg-accent transition-all duration-700"
              style={{ width: `${hybWidth}%` }}
            />
          </div>
        </div>
      </div>
    </div>
  );
}

function RankPill({ rank }: { rank: number | null }) {
  if (rank == null) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[#FEF2F2] px-2 py-0.5 font-mono text-[10.5px] font-semibold text-[#B42318]">
        <XCircle className="h-3 w-3" />
        Miss
      </span>
    );
  }
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-mono text-[10.5px] font-semibold ${
        rank === 1
          ? "bg-accent-soft text-accent-ink"
          : "bg-parchment text-ink-secondary"
      }`}
    >
      <CheckCircle2 className="h-3 w-3" />#{rank}
    </span>
  );
}

export default function EvalsPage() {
  const [data, setData] = useState<EvalResults | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState<string>("all");

  useEffect(() => {
    let active = true;
    fetchEvals()
      .then((res) => {
        if (active) {
          setData(res);
          setError(null);
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load evaluation results.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const categories = data
    ? ["all", ...Array.from(new Set(data.questions.map((q) => q.category)))]
    : ["all"];

  const filteredQuestions = data
    ? categoryFilter === "all"
      ? data.questions
      : data.questions.filter((q) => q.category === categoryFilter)
    : [];

  return (
    <div className="canvas-grid min-h-dvh">
      {/* Top Nav */}
      <header className="sticky top-0 z-20 border-b border-hairline bg-surface/90 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-hairline-strong hover:text-ink"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Chat
            </Link>
            <div className="hidden items-center gap-2 sm:flex">
              <BarChart3 className="h-4 w-4 text-accent" />
              <span className="font-display text-sm font-bold text-ink">
                Evaluation Scorecard
              </span>
            </div>
          </div>

          {data && (
            <span className="rounded-full border border-hairline bg-parchment/70 px-3 py-1 font-mono text-[10.5px] font-medium text-ink-secondary">
              {data.doc_set} · {data.total_questions} questions · top-{data.top_k}
            </span>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
        {/* Heading */}
        <div className="animate-fade-up mb-8">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-accent/25 bg-accent-soft px-3 py-1 font-mono text-[11px] font-semibold text-accent-ink">
            <Sparkles className="h-3 w-3" />
            Retrieval & Grounding Benchmark
          </span>
          <h1 className="mt-3 font-display text-3xl font-bold tracking-tight text-ink sm:text-4xl">
            Vector Search vs <span className="text-accent">Hybrid RRF</span>
          </h1>
          <p className="mt-2 max-w-2xl text-[14.5px] leading-relaxed text-ink-secondary">
            Side-by-side evaluation across 20 FastAPI technical questions comparing dense{" "}
            <code className="rounded bg-parchment px-1.5 py-0.5 font-mono text-xs text-ink">pgvector</code>{" "}
            cosine similarity against Reciprocal Rank Fusion (full-text + vector), with
            Ragas-style faithfulness and context recall scoring.
          </p>
        </div>

        {/* Loading State */}
        {loading && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[...Array(4)].map((_, i) => (
              <div key={i} className="h-28 animate-pulse rounded-xl border border-hairline bg-surface" />
            ))}
          </div>
        )}

        {/* Error / Missing Eval Results */}
        {!loading && error && (
          <div className="rounded-2xl border border-[#F4D9A3] bg-[#FEF6E7] p-6">
            <div className="flex items-start gap-3">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-[#B45309]" />
              <div>
                <h2 className="font-display text-base font-bold text-[#92400E]">
                  Evaluation data not available
                </h2>
                <p className="mt-1 text-sm text-[#A16207]">{error}</p>
                <p className="mt-3 font-mono text-xs text-[#92400E]">
                  Generate it with:{" "}
                  <code className="rounded bg-white/70 px-2 py-0.5">
                    python backend/scripts/evaluate.py
                  </code>
                </p>
              </div>
            </div>
          </div>
        )}

        {/* Loaded Scorecard */}
        {!loading && data && (
          <div className="space-y-8">
            {/* KPI Summary Cards */}
            <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-hairline bg-surface p-4 shadow-[0_1px_2px_rgba(21,23,26,0.03)]">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-ink-muted">
                    <Target className="h-3.5 w-3.5 text-accent" />
                    Hit-Rate@{data.top_k}
                  </span>
                  <DeltaBadge {...fmtDeltaPct(data.summary.delta_hybrid_minus_vector.hit_rate_at_5)} />
                </div>
                <p className="mt-2 font-display text-3xl font-bold text-ink">
                  {fmtPct(data.summary.hybrid.hit_rate_at_5)}
                </p>
                <p className="mt-1 font-mono text-[11px] text-ink-muted">
                  Hybrid {data.summary.hybrid.hits}/{data.summary.hybrid.total} vs Vector{" "}
                  {fmtPct(data.summary.vector.hit_rate_at_5)}
                </p>
              </div>

              <div className="rounded-xl border border-hairline bg-surface p-4 shadow-[0_1px_2px_rgba(21,23,26,0.03)]">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-ink-muted">
                    <Trophy className="h-3.5 w-3.5 text-accent" />
                    MRR@{data.top_k}
                  </span>
                  <DeltaBadge {...fmtDeltaNum(data.summary.delta_hybrid_minus_vector.mrr_at_5)} />
                </div>
                <p className="mt-2 font-display text-3xl font-bold text-ink">
                  {data.summary.hybrid.mrr_at_5.toFixed(3)}
                </p>
                <p className="mt-1 font-mono text-[11px] text-ink-muted">
                  vs Vector {data.summary.vector.mrr_at_5.toFixed(3)} · Wins H:{data.summary.wins.hybrid} V:{data.summary.wins.vector} T:{data.summary.wins.tie}
                </p>
              </div>

              <div className="rounded-xl border border-hairline bg-surface p-4 shadow-[0_1px_2px_rgba(21,23,26,0.03)]">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-ink-muted">
                    <ShieldCheck className="h-3.5 w-3.5 text-accent" />
                    Faithfulness
                  </span>
                  <DeltaBadge {...fmtDeltaPct(data.summary.delta_hybrid_minus_vector.avg_faithfulness)} />
                </div>
                <p className="mt-2 font-display text-3xl font-bold text-ink">
                  {fmtPct(data.summary.hybrid.avg_faithfulness)}
                </p>
                <p className="mt-1 font-mono text-[11px] text-ink-muted">
                  vs Vector {fmtPct(data.summary.vector.avg_faithfulness)}
                </p>
              </div>

              <div className="rounded-xl border border-hairline bg-surface p-4 shadow-[0_1px_2px_rgba(21,23,26,0.03)]">
                <div className="flex items-center justify-between">
                  <span className="inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-ink-muted">
                    <Clock className="h-3.5 w-3.5 text-accent" />
                    Avg Latency
                  </span>
                  <span className="rounded-full border border-hairline bg-parchment px-2 py-0.5 font-mono text-[10.5px] font-medium text-ink-secondary">
                    DB only
                  </span>
                </div>
                <p className="mt-2 font-display text-3xl font-bold text-ink">
                  {Math.round(data.summary.hybrid.avg_latency_ms)}ms
                </p>
                <p className="mt-1 font-mono text-[11px] text-ink-muted">
                  vs Vector {Math.round(data.summary.vector.avg_latency_ms)}ms
                </p>
              </div>
            </section>

            {/* Visual Comparison Bars */}
            <section className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
              <ComparisonBar
                label={`Hit-Rate@${data.top_k}`}
                vectorVal={data.summary.vector.hit_rate_at_5}
                hybridVal={data.summary.hybrid.hit_rate_at_5}
                format={fmtPct}
                maxOverride={1}
              />
              <ComparisonBar
                label={`MRR@${data.top_k}`}
                vectorVal={data.summary.vector.mrr_at_5}
                hybridVal={data.summary.hybrid.mrr_at_5}
                format={(v) => (v == null ? "—" : v.toFixed(3))}
                maxOverride={1}
              />
              <ComparisonBar
                label="Faithfulness"
                vectorVal={data.summary.vector.avg_faithfulness}
                hybridVal={data.summary.hybrid.avg_faithfulness}
                format={fmtPct}
                maxOverride={1}
              />
              <ComparisonBar
                label="Context Recall"
                vectorVal={data.summary.vector.avg_context_recall}
                hybridVal={data.summary.hybrid.avg_context_recall}
                format={fmtPct}
                maxOverride={1}
              />
            </section>

            {/* Side-by-Side Summary Table */}
            <section className="overflow-hidden rounded-2xl border border-hairline bg-surface shadow-[0_1px_2px_rgba(21,23,26,0.03)]">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-5 py-3.5">
                <h2 className="font-display text-base font-bold text-ink">
                  Side-by-Side Summary
                </h2>
                <span className="font-mono text-[11px] text-ink-muted">
                  {data.embedding_model} · {data.llm_model}
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-hairline bg-parchment/70 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
                    <tr>
                      <th className="px-5 py-3">Metric</th>
                      <th className="px-5 py-3">Vector Only</th>
                      <th className="px-5 py-3 text-accent-ink">Hybrid RRF</th>
                      <th className="px-5 py-3">Delta (Hybrid − Vector)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline">
                    <tr>
                      <td className="px-5 py-3 font-medium text-ink">Hit-Rate@{data.top_k}</td>
                      <td className="px-5 py-3 font-mono text-ink-secondary">{fmtPct(data.summary.vector.hit_rate_at_5)}</td>
                      <td className="px-5 py-3 font-mono font-semibold text-accent-ink">{fmtPct(data.summary.hybrid.hit_rate_at_5)}</td>
                      <td className="px-5 py-3"><DeltaBadge {...fmtDeltaPct(data.summary.delta_hybrid_minus_vector.hit_rate_at_5)} /></td>
                    </tr>
                    <tr>
                      <td className="px-5 py-3 font-medium text-ink">MRR@{data.top_k}</td>
                      <td className="px-5 py-3 font-mono text-ink-secondary">{data.summary.vector.mrr_at_5.toFixed(3)}</td>
                      <td className="px-5 py-3 font-mono font-semibold text-accent-ink">{data.summary.hybrid.mrr_at_5.toFixed(3)}</td>
                      <td className="px-5 py-3"><DeltaBadge {...fmtDeltaNum(data.summary.delta_hybrid_minus_vector.mrr_at_5)} /></td>
                    </tr>
                    <tr>
                      <td className="px-5 py-3 font-medium text-ink">Faithfulness (LLM Judge)</td>
                      <td className="px-5 py-3 font-mono text-ink-secondary">{fmtPct(data.summary.vector.avg_faithfulness)}</td>
                      <td className="px-5 py-3 font-mono font-semibold text-accent-ink">{fmtPct(data.summary.hybrid.avg_faithfulness)}</td>
                      <td className="px-5 py-3"><DeltaBadge {...fmtDeltaPct(data.summary.delta_hybrid_minus_vector.avg_faithfulness)} /></td>
                    </tr>
                    <tr>
                      <td className="px-5 py-3 font-medium text-ink">Context Recall (LLM Judge)</td>
                      <td className="px-5 py-3 font-mono text-ink-secondary">{fmtPct(data.summary.vector.avg_context_recall)}</td>
                      <td className="px-5 py-3 font-mono font-semibold text-accent-ink">{fmtPct(data.summary.hybrid.avg_context_recall)}</td>
                      <td className="px-5 py-3"><DeltaBadge {...fmtDeltaPct(data.summary.delta_hybrid_minus_vector.avg_context_recall)} /></td>
                    </tr>
                    <tr>
                      <td className="px-5 py-3 font-medium text-ink">Avg / Median Retrieval Latency</td>
                      <td className="px-5 py-3 font-mono text-ink-secondary">
                        {data.summary.vector.avg_latency_ms.toFixed(1)}ms / {data.summary.vector.median_latency_ms.toFixed(1)}ms
                      </td>
                      <td className="px-5 py-3 font-mono font-semibold text-accent-ink">
                        {data.summary.hybrid.avg_latency_ms.toFixed(1)}ms / {data.summary.hybrid.median_latency_ms.toFixed(1)}ms
                      </td>
                      <td className="px-5 py-3 font-mono text-xs text-ink-muted">
                        {data.summary.delta_hybrid_minus_vector.avg_latency_ms != null
                          ? `${data.summary.delta_hybrid_minus_vector.avg_latency_ms >= 0 ? "+" : ""}${data.summary.delta_hybrid_minus_vector.avg_latency_ms.toFixed(1)}ms`
                          : "—"}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>

            {/* Per-Question Breakdown */}
            <section className="overflow-hidden rounded-2xl border border-hairline bg-surface shadow-[0_1px_2px_rgba(21,23,26,0.03)]">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline px-5 py-3.5">
                <h2 className="font-display text-base font-bold text-ink">
                  Per-Question Breakdown ({filteredQuestions.length})
                </h2>
                <div className="flex flex-wrap gap-1.5">
                  {categories.map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setCategoryFilter(cat)}
                      className={`rounded-full px-2.5 py-1 font-mono text-[10.5px] font-medium capitalize transition-colors ${
                        categoryFilter === cat
                          ? "bg-ink text-white"
                          : "border border-hairline bg-parchment/60 text-ink-secondary hover:bg-parchment"
                      }`}
                    >
                      {cat.replace("_", " ")}
                    </button>
                  ))}
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-hairline bg-parchment/70 font-mono text-[10.5px] uppercase tracking-wider text-ink-muted">
                    <tr>
                      <th className="px-4 py-3">ID</th>
                      <th className="px-4 py-3">Question & Expected Source</th>
                      <th className="px-4 py-3">Vector</th>
                      <th className="px-4 py-3">Hybrid</th>
                      <th className="px-4 py-3">Faithfulness (V/H)</th>
                      <th className="px-4 py-3">Recall (V/H)</th>
                      <th className="px-4 py-3">Winner</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline">
                    {filteredQuestions.map((row) => {
                      const expected = row.expected_urls[0];
                      const safeExpected = expected && isSafeHttpUrl(expected) ? expected : undefined;
                      return (
                        <tr key={row.id} className="hover:bg-parchment/30">
                          <td className="px-4 py-3 font-mono font-semibold text-ink-muted">
                            {row.id}
                          </td>
                          <td className="max-w-sm px-4 py-3">
                            <p className="font-medium leading-snug text-ink">{row.question}</p>
                            <div className="mt-1 flex flex-wrap items-center gap-2">
                              <span className="rounded bg-parchment px-1.5 py-0.5 font-mono text-[10px] capitalize text-ink-secondary">
                                {row.category.replace("_", " ")}
                              </span>
                              {safeExpected && (
                                <a
                                  href={safeExpected}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-center gap-0.5 truncate font-mono text-[10px] text-accent-ink hover:underline"
                                >
                                  {expected.replace("https://fastapi.tiangolo.com", "")}
                                  <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                                </a>
                              )}
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <RankPill rank={row.vector.rank} />
                            <span className="mt-1 block font-mono text-[10px] text-ink-muted">
                              {Math.round(row.vector.latency_ms)}ms
                            </span>
                          </td>
                          <td className="px-4 py-3">
                            <RankPill rank={row.hybrid.rank} />
                            <span className="mt-1 block font-mono text-[10px] text-ink-muted">
                              {Math.round(row.hybrid.latency_ms)}ms
                            </span>
                          </td>
                          <td className="px-4 py-3 font-mono text-ink-secondary">
                            {fmtPct(row.vector.faithfulness)} /{" "}
                            <span className="font-semibold text-accent-ink">
                              {fmtPct(row.hybrid.faithfulness)}
                            </span>
                          </td>
                          <td className="px-4 py-3 font-mono text-ink-secondary">
                            {fmtPct(row.vector.context_recall)} /{" "}
                            <span className="font-semibold text-accent-ink">
                              {fmtPct(row.hybrid.context_recall)}
                            </span>
                          </td>
                          <td className="px-4 py-3">
                            {row.winner === "hybrid" ? (
                              <span className="inline-flex items-center rounded-full bg-accent-soft px-2 py-0.5 font-mono text-[10.5px] font-semibold text-accent-ink">
                                Hybrid
                              </span>
                            ) : row.winner === "vector" ? (
                              <span className="inline-flex items-center rounded-full bg-ink/10 px-2 py-0.5 font-mono text-[10.5px] font-semibold text-ink">
                                Vector
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-0.5 rounded-full bg-parchment px-2 py-0.5 font-mono text-[10.5px] text-ink-muted">
                                <Minus className="h-3 w-3" />
                                Tie
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>

            {/* Footer Metadata */}
            <p className="text-center font-mono text-[11px] text-ink-muted">
              Generated {new Date(data.generated_at).toLocaleString()} · Saved at{" "}
              <code className="rounded bg-parchment px-1.5 py-0.5">backend/eval_results.json</code>
            </p>
          </div>
        )}
      </main>
    </div>
  );
}
