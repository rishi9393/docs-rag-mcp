"use client";

import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import {
  AlertCircle,
  ArrowUp,
  Menu,
  Plus,
  ShieldCheck,
  Square,
  X,
} from "lucide-react";
import { DocsSidebar } from "@/components/DocsSidebar";
import { MessageBubble } from "@/components/MessageBubble";
import { SamplePrompts } from "@/components/SamplePrompts";
import { fetchHealth, fetchSources, RateLimitError, streamChat } from "@/lib/api";
import type {
  ChatHistoryItem,
  ChatTurn,
  HealthResponse,
  RetrievalMode,
  SourcesResponse,
} from "@/lib/types";

function makeId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export default function HomePage() {
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("hybrid");
  const [isStreaming, setIsStreaming] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthOffline, setHealthOffline] = useState(false);
  const [sources, setSources] = useState<SourcesResponse | null>(null);
  const [sourcesLoading, setSourcesLoading] = useState(true);
  const [sourcesError, setSourcesError] = useState<string | null>(null);

  const [banner, setBanner] = useState<{ kind: "rate_limit" | "error"; message: string } | null>(
    null
  );
  const [cooldown, setCooldown] = useState(0);

  const abortRef = useRef<AbortController | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  // Load corpus metadata and API health on mount
  useEffect(() => {
    let active = true;

    fetchHealth()
      .then((data) => {
        if (active) {
          setHealth(data);
          setHealthOffline(false);
        }
      })
      .catch(() => {
        if (active) setHealthOffline(true);
      });

    fetchSources()
      .then((data) => {
        if (active) {
          setSources(data);
          setSourcesError(null);
        }
      })
      .catch(() => {
        if (active) setSourcesError("Could not reach FastAPI backend at /api/sources.");
      })
      .finally(() => {
        if (active) setSourcesLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  // Countdown timer after HTTP 429 rate limit
  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setInterval(() => {
      setCooldown((prev) => {
        if (prev <= 1) {
          setBanner((b) => (b?.kind === "rate_limit" ? null : b));
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [cooldown]);

  // Smooth auto-scroll while streaming
  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  // Auto-resize composer textarea
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [input]);

  const stopStreaming = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    setTurns((prev) =>
      prev.map((t) => (t.isStreaming ? { ...t, isStreaming: false } : t))
    );
  }, []);

  const resetChat = useCallback(() => {
    stopStreaming();
    setTurns([]);
    setBanner(null);
    setInput("");
    textareaRef.current?.focus();
  }, [stopStreaming]);

  const submitQuestion = useCallback(
    async (rawQuestion: string) => {
      const question = rawQuestion.trim();
      if (!question || isStreaming || cooldown > 0) return;

      setBanner(null);
      setInput("");

      const history: ChatHistoryItem[] = turns
        .filter((t) => !t.error && !t.notFound && t.content.trim().length > 0)
        .slice(-6)
        .map((t) => ({ role: t.role, content: t.content.slice(0, 1800) }));

      const userTurn: ChatTurn = {
        id: makeId(),
        role: "user",
        content: question,
      };
      const assistantId = makeId();
      const assistantTurn: ChatTurn = {
        id: assistantId,
        role: "assistant",
        content: "",
        mode,
        isStreaming: true,
      };

      setTurns((prev) => [...prev, userTurn, assistantTurn]);
      setIsStreaming(true);

      const controller = new AbortController();
      abortRef.current = controller;

      const patchAssistant = (updater: (turn: ChatTurn) => ChatTurn) => {
        setTurns((prev) =>
          prev.map((t) => (t.id === assistantId ? updater(t) : t))
        );
      };

      try {
        await streamChat(
          { question, mode, history, signal: controller.signal },
          {
            onSources: (payload) => {
              patchAssistant((t) => ({
                ...t,
                mode: payload.mode,
                citations: payload.citations,
                retrievalMs: payload.retrieval_ms,
                maxScore: payload.max_score,
                notFound: payload.not_found,
              }));
            },
            onDelta: (text) => {
              patchAssistant((t) => ({
                ...t,
                content: t.content + text,
              }));
            },
            onDone: (payload) => {
              patchAssistant((t) => ({
                ...t,
                notFound: payload.not_found,
                latencyMs: payload.latency_ms,
                isStreaming: false,
              }));
            },
            onError: (message) => {
              patchAssistant((t) => ({
                ...t,
                error: message,
                isStreaming: false,
              }));
            },
          }
        );
      } catch (err) {
        if ((err as Error)?.name === "AbortError") {
          patchAssistant((t) => ({ ...t, isStreaming: false }));
        } else if (err instanceof RateLimitError) {
          setCooldown(err.retryAfterSeconds);
          setBanner({ kind: "rate_limit", message: err.message });
          patchAssistant((t) => ({
            ...t,
            error: `Rate limit reached. You can ask again in ${err.retryAfterSeconds}s.`,
            isStreaming: false,
          }));
        } else {
          const message =
            err instanceof Error
              ? err.message
              : "Could not reach the backend server. Check that FastAPI is running.";
          setBanner({ kind: "error", message });
          patchAssistant((t) => ({
            ...t,
            error: message,
            isStreaming: false,
          }));
        }
      } finally {
        abortRef.current = null;
        setIsStreaming(false);
        patchAssistant((t) => (t.isStreaming ? { ...t, isStreaming: false } : t));
      }
    },
    [cooldown, isStreaming, mode, turns]
  );

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submitQuestion(input);
    }
  };

  const statusColor = healthOffline
    ? "bg-[#B42318]"
    : health?.status === "ok"
      ? "bg-[#0D9488]"
      : "bg-[#D97706]";

  const statusLabel = healthOffline
    ? "API offline"
    : health?.status === "ok"
      ? `${health.indexed_chunks ?? ""} chunks live`.trim()
      : "Connecting…";

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-canvas">
      <DocsSidebar
        sources={sources}
        sourcesLoading={sourcesLoading}
        sourcesError={sourcesError}
        mode={mode}
        onModeChange={setMode}
        mobileOpen={mobileSidebarOpen}
        onCloseMobile={() => setMobileSidebarOpen(false)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-hairline bg-surface/90 px-4 backdrop-blur-sm">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              aria-label="Open documentation sidebar"
              className="rounded-lg p-1.5 text-ink-secondary hover:bg-parchment hover:text-ink lg:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <span className="font-display text-sm font-bold text-ink lg:hidden">
              DocProof RAG
            </span>
            <span className="hidden items-center gap-1.5 rounded-full border border-hairline bg-parchment/70 px-2.5 py-0.5 font-mono text-[11px] font-medium text-ink-secondary sm:inline-flex">
              <ShieldCheck className="h-3.5 w-3.5 text-accent" />
              {mode === "hybrid" ? "Hybrid Search (RRF)" : "Vector-Only Baseline"}
            </span>
          </div>

          <div className="flex items-center gap-3">
            <div className="hidden items-center gap-1.5 font-mono text-[11px] text-ink-muted sm:flex">
              <span className={`h-2 w-2 rounded-full ${statusColor}`} />
              <span>{statusLabel}</span>
            </div>
            {turns.length > 0 && (
              <button
                type="button"
                onClick={resetChat}
                className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-hairline-strong hover:text-ink"
              >
                <Plus className="h-3.5 w-3.5" />
                New chat
              </button>
            )}
          </div>
        </header>

        {/* Rate-limit / Error Banner */}
        {banner && (
          <div
            role="alert"
            className={`flex shrink-0 items-center justify-between gap-3 border-b px-4 py-2 text-xs ${
              banner.kind === "rate_limit"
                ? "border-[#F4D9A3] bg-[#FEF6E7] text-[#92400E]"
                : "border-[#F5C2C0] bg-[#FEF2F2] text-[#B42318]"
            }`}
          >
            <span className="flex items-center gap-2">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              {banner.kind === "rate_limit" && cooldown > 0
                ? `Rate limit reached — please wait ${cooldown}s before sending another question.`
                : banner.message}
            </span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              aria-label="Dismiss alert"
              className="rounded p-0.5 hover:bg-black/5"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Chat Canvas */}
        <main className="canvas-grid min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-6">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
            {turns.length === 0 ? (
              <div className="animate-fade-up flex flex-col justify-center py-6 sm:py-12">
                <span className="mb-3 inline-flex w-fit items-center gap-1.5 rounded-full border border-accent/25 bg-accent-soft px-3 py-1 font-mono text-[11px] font-semibold text-accent-ink">
                  No login required · Strictly grounded answers
                </span>
                <h1 className="font-display text-3xl font-bold leading-[1.12] tracking-tight text-ink sm:text-4xl">
                  Ask the {sources?.doc_set ? `${sources.doc_set.charAt(0).toUpperCase()}${sources.doc_set.slice(1)}` : "FastAPI"} docs,
                  <br />
                  <span className="text-accent">with verifiable citations.</span>
                </h1>
                <p className="mt-3 max-w-xl text-[15px] leading-relaxed text-ink-secondary">
                  Powered by PostgreSQL hybrid search (full-text + pgvector RRF). Every
                  answer links back to the exact official doc page — or refuses with{" "}
                  <code className="rounded bg-parchment px-1.5 py-0.5 font-mono text-xs text-ink">
                    Not found in the indexed docs.
                  </code>
                </p>

                <div className="mt-8">
                  <p className="mb-3 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-muted">
                    Try a sample question
                  </p>
                  <SamplePrompts
                    onSelect={(q) => void submitQuestion(q)}
                    disabled={isStreaming || cooldown > 0}
                  />
                </div>
              </div>
            ) : (
              turns.map((turn) => <MessageBubble key={turn.id} turn={turn} />)
            )}
            <div ref={scrollEndRef} />
          </div>
        </main>

        {/* Sticky Composer */}
        <footer className="shrink-0 border-t border-hairline bg-surface/95 px-4 py-3 backdrop-blur-sm sm:px-6">
          <div className="mx-auto max-w-3xl">
            <div className="flex items-end gap-2 rounded-2xl border border-hairline-strong bg-surface p-2 shadow-[0_2px_10px_rgba(21,23,26,0.04)] focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/15">
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                disabled={cooldown > 0}
                placeholder={
                  cooldown > 0
                    ? `Rate limited — wait ${cooldown}s…`
                    : "Ask anything about the indexed FastAPI docs…"
                }
                className="max-h-40 min-h-[38px] flex-1 resize-none bg-transparent px-2 py-1.5 text-[14.5px] leading-relaxed text-ink placeholder:text-ink-muted focus:outline-none disabled:opacity-60"
              />
              {isStreaming ? (
                <button
                  type="button"
                  onClick={stopStreaming}
                  aria-label="Stop generating"
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-ink text-white transition-colors hover:bg-ink/85"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => void submitQuestion(input)}
                  disabled={!input.trim() || cooldown > 0}
                  aria-label="Send question"
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-accent text-white transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-hairline disabled:text-ink-muted"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              )}
            </div>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2 px-1 font-mono text-[10.5px] text-ink-muted">
              <span>
                Enter to send · Shift+Enter for newline
              </span>
              <span>
                {sources
                  ? `Grounded in ${sources.total_chunks} chunks across ${sources.total_docs} pages`
                  : "Strictly grounded in indexed docs"}
              </span>
            </div>
          </div>
        </footer>
      </div>
    </div>
  );
}
