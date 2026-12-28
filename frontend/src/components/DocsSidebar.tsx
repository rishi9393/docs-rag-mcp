"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import {
  BarChart3,
  BookMarked,
  Database,
  ExternalLink,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import { isSafeHttpUrl } from "@/lib/api";
import type { RetrievalMode, SourcesResponse } from "@/lib/types";

interface DocsSidebarProps {
  sources: SourcesResponse | null;
  sourcesLoading: boolean;
  sourcesError: string | null;
  mode: RetrievalMode;
  onModeChange: (mode: RetrievalMode) => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function DocsSidebar({
  sources,
  sourcesLoading,
  sourcesError,
  mode,
  onModeChange,
  mobileOpen,
  onCloseMobile,
}: DocsSidebarProps) {
  const [filter, setFilter] = useState("");

  const filteredSources = useMemo(() => {
    if (!sources) return [];
    const q = filter.trim().toLowerCase();
    if (!q) return sources.sources;
    return sources.sources.filter(
      (s) =>
        s.title.toLowerCase().includes(q) ||
        s.url.toLowerCase().includes(q) ||
        s.sections.some((sec) => sec.toLowerCase().includes(q))
    );
  }, [sources, filter]);

  const inner = (
    <div className="flex h-full flex-col bg-surface">
      {/* Brand Lockup */}
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-hairline px-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white shadow-sm">
            <BookMarked className="h-4 w-4" />
          </div>
          <div>
            <p className="font-display text-sm font-bold leading-none tracking-tight text-ink">
              DocProof RAG
            </p>
            <p className="mt-0.5 font-mono text-[10px] text-ink-muted">
              Hybrid + MCP
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close sidebar"
          className="rounded-lg p-1.5 text-ink-muted hover:bg-parchment hover:text-ink lg:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Corpus Summary Card */}
      <div className="border-b border-hairline p-4">
        <div className="rounded-xl border border-hairline bg-parchment/70 p-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-secondary">
              <Database className="h-3 w-3 text-accent" />
              Indexed Corpus
            </span>
            <span className="rounded-full bg-accent-soft px-2 py-0.5 font-mono text-[10px] font-semibold text-accent-ink">
              {sources ? sources.doc_version : "—"}
            </span>
          </div>

          <p className="mt-2 font-display text-base font-bold capitalize text-ink">
            {sources ? `${sources.doc_set} Docs` : sourcesLoading ? "Loading…" : "Unavailable"}
          </p>

          {sources ? (
            <div className="mt-2 grid grid-cols-2 gap-2 border-t border-hairline pt-2 font-mono text-[11px]">
              <div>
                <span className="block text-[10px] text-ink-muted">Pages</span>
                <span className="font-semibold text-ink">{sources.total_docs}</span>
              </div>
              <div>
                <span className="block text-[10px] text-ink-muted">Chunks</span>
                <span className="font-semibold text-ink">{sources.total_chunks}</span>
              </div>
            </div>
          ) : sourcesError ? (
            <p className="mt-1.5 text-[11px] leading-snug text-[#B42318]">
              {sourcesError}
            </p>
          ) : null}
        </div>

        {/* Retrieval Mode Switcher */}
        <div className="mt-3.5">
          <label className="mb-1.5 flex items-center gap-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
            <Sparkles className="h-3 w-3 text-accent" />
            Retrieval Strategy
          </label>
          <div className="grid grid-cols-2 gap-1 rounded-lg border border-hairline bg-parchment p-1">
            {(["hybrid", "vector"] as const).map((option) => {
              const active = mode === option;
              return (
                <button
                  key={option}
                  type="button"
                  onClick={() => onModeChange(option)}
                  className={`rounded-md px-2 py-1.5 font-mono text-[11px] font-semibold transition-all ${
                    active
                      ? "bg-surface text-accent-ink shadow-sm ring-1 ring-hairline"
                      : "text-ink-muted hover:text-ink"
                  }`}
                >
                  {option === "hybrid" ? "Hybrid RRF" : "Vector Only"}
                </button>
              );
            })}
          </div>
          <p className="mt-1.5 text-[11px] leading-snug text-ink-muted">
            {mode === "hybrid"
              ? "Fuses keyword (FTS) + semantic cosine search via RRF."
              : "Dense pgvector cosine similarity baseline."}
          </p>
        </div>
      </div>

      {/* Searchable Indexed Pages */}
      <div className="flex min-h-0 flex-1 flex-col p-3">
        <div className="relative mb-2.5">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-ink-muted" />
          <input
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter indexed docs…"
            className="w-full rounded-lg border border-hairline bg-parchment/60 py-1.5 pl-8 pr-3 text-xs text-ink placeholder:text-ink-muted focus:border-accent focus:bg-surface focus:outline-none"
          />
        </div>

        <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto pr-1">
          {sourcesLoading && (
            <div className="space-y-2 p-2">
              {[...Array(6)].map((_, i) => (
                <div key={i} className="h-7 animate-pulse rounded-md bg-parchment" />
              ))}
            </div>
          )}

          {!sourcesLoading && filteredSources.length === 0 && (
            <p className="px-2 py-4 text-center text-xs text-ink-muted">
              {sources ? "No pages match that filter." : "Start the FastAPI backend to load sources."}
            </p>
          )}

          {filteredSources.map((src) => {
            const safe = isSafeHttpUrl(src.url);
            const cleanTitle = src.title.replace(/`/g, "");
            return (
              <a
                key={src.url}
                href={safe ? src.url : undefined}
                target="_blank"
                rel="noopener noreferrer"
                className="group flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs transition-colors hover:bg-parchment"
              >
                <span className="truncate text-ink-secondary group-hover:text-ink">
                  {cleanTitle}
                </span>
                <span className="flex shrink-0 items-center gap-1 font-mono text-[10px] text-ink-muted">
                  {src.chunk_count}
                  <ExternalLink className="h-2.5 w-2.5 opacity-0 transition-opacity group-hover:opacity-100" />
                </span>
              </a>
            );
          })}
        </div>
      </div>

      {/* Footer Nav -> Evals */}
      <div className="border-t border-hairline p-3">
        <Link
          href="/evals"
          onClick={onCloseMobile}
          className="flex items-center justify-between rounded-xl border border-hairline bg-parchment/60 px-3 py-2.5 text-xs font-medium text-ink transition-colors hover:border-accent/50 hover:bg-accent-soft/50"
        >
          <span className="flex items-center gap-2">
            <BarChart3 className="h-4 w-4 text-accent" />
            Eval Scorecard
          </span>
          <span className="font-mono text-[10px] text-ink-muted">/evals</span>
        </Link>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop persistent sidebar */}
      <aside className="hidden h-full w-[280px] shrink-0 border-r border-hairline lg:block">
        {inner}
      </aside>

      {/* Mobile slide-over drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <button
            type="button"
            aria-label="Dismiss sidebar"
            onClick={onCloseMobile}
            className="fixed inset-0 bg-ink/30 backdrop-blur-[1px]"
          />
          <aside className="relative z-10 h-full w-[288px] max-w-[85vw] border-r border-hairline shadow-xl">
            {inner}
          </aside>
        </div>
      )}
    </>
  );
}
