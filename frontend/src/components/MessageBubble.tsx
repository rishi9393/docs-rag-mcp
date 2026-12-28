"use client";

import { useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import { AlertTriangle, BookOpen, Check, Copy, ExternalLink, SearchX } from "lucide-react";
import { isSafeHttpUrl } from "@/lib/api";
import type { ChatTurn } from "@/lib/types";
import { CitationChip } from "./CitationChip";

interface CodeBlockProps {
  children?: ReactNode;
  className?: string;
}

function extractText(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractText).join("");
  if (node && typeof node === "object" && "props" in node) {
    const el = node as { props?: { children?: ReactNode } };
    return extractText(el.props?.children);
  }
  return "";
}

function PreWithCopy({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const codeText = extractText(children).replace(/\n$/, "");

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(codeText);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable
    }
  };

  return (
    <div className="group relative my-3 overflow-hidden rounded-xl border border-[#242A33] bg-[#12151A]">
      <div className="flex items-center justify-between border-b border-white/10 bg-white/[0.03] px-3.5 py-1.5">
        <span className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
          Code
        </span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 font-mono text-[11px] text-slate-300 transition-colors hover:bg-white/10 hover:text-white"
        >
          {copied ? (
            <>
              <Check className="h-3 w-3 text-emerald-400" />
              Copied
            </>
          ) : (
            <>
              <Copy className="h-3 w-3" />
              Copy
            </>
          )}
        </button>
      </div>
      <pre className="overflow-x-auto p-4 text-[13px] leading-relaxed text-slate-100">
        {children}
      </pre>
    </div>
  );
}

interface MessageBubbleProps {
  turn: ChatTurn;
}

export function MessageBubble({ turn }: MessageBubbleProps) {
  if (turn.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-ink px-4 py-3 text-[14.5px] leading-relaxed text-[#F7F6F2] shadow-sm sm:max-w-[75%]">
          {turn.content}
        </div>
      </div>
    );
  }

  const showNotFoundBanner = !turn.isStreaming && turn.notFound;
  const hasCitations = Boolean(turn.citations && turn.citations.length > 0 && !turn.notFound);
  const isWaitingForFirstToken = Boolean(turn.isStreaming && !turn.content && !turn.error);

  return (
    <div className="flex items-start gap-3">
      <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-hairline bg-surface shadow-sm">
        <BookOpen className="h-4 w-4 text-accent" />
      </div>

      <div className="min-w-0 flex-1 space-y-3">
        <div className="rounded-2xl rounded-tl-md border border-hairline bg-surface px-4 py-3.5 shadow-[0_1px_2px_rgba(21,23,26,0.03)] sm:px-5 sm:py-4">
          {turn.error ? (
            <div className="flex items-start gap-2.5 rounded-lg border border-[#F5C2C0] bg-[#FEF2F2] px-3.5 py-2.5 text-sm text-[#B42318]">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{turn.error}</span>
            </div>
          ) : isWaitingForFirstToken ? (
            <div className="flex items-center gap-2 py-1 text-sm text-ink-muted">
              <span className="flex gap-1">
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent [animation-delay:-0.2s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent [animation-delay:-0.1s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent" />
              </span>
              <span className="font-mono text-xs">
                Searching indexed docs ({turn.mode === "vector" ? "Vector" : "Hybrid RRF"})…
              </span>
            </div>
          ) : showNotFoundBanner ? (
            <div className="flex items-start gap-3 rounded-xl border border-[#F4D9A3] bg-[#FEF6E7] px-4 py-3">
              <SearchX className="mt-0.5 h-4 w-4 shrink-0 text-[#B45309]" />
              <div>
                <p className="font-display text-sm font-semibold text-[#92400E]">
                  Not found in the indexed docs.
                </p>
                <p className="mt-1 text-xs leading-relaxed text-[#A16207]">
                  The closest documentation chunk did not meet our grounding threshold
                  {turn.maxScore != null ? ` (best similarity: ${Math.round(turn.maxScore * 100)}%)` : ""}.
                  Try rephrasing with a specific FastAPI concept or check the indexed pages in the sidebar.
                </p>
              </div>
            </div>
          ) : (
            <div className="doc-prose text-[14.5px] leading-[1.7] text-ink">
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                rehypePlugins={[rehypeHighlight]}
                components={{
                  pre: ({ children }) => <PreWithCopy>{children}</PreWithCopy>,
                  code: ({ className, children }: CodeBlockProps) => {
                    const isBlock = Boolean(className?.includes("hljs") || className?.includes("language-"));
                    if (isBlock) {
                      return <code className={className}>{children}</code>;
                    }
                    return (
                      <code className="rounded bg-parchment px-1.5 py-0.5 font-mono text-[12.5px] font-medium text-[#0B4F4A]">
                        {children}
                      </code>
                    );
                  },
                  a: ({ href, children }) => {
                    if (!href || !isSafeHttpUrl(href)) {
                      return <span className="font-medium text-ink">{children}</span>;
                    }
                    return (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-baseline gap-0.5 rounded bg-accent-soft/70 px-1 py-0 text-[13.5px] font-medium text-accent-ink underline decoration-accent/40 underline-offset-2 transition-colors hover:bg-accent-soft hover:decoration-accent"
                      >
                        {children}
                        <ExternalLink className="mb-0.5 inline h-2.5 w-2.5 shrink-0 opacity-70" />
                      </a>
                    );
                  },
                }}
              >
                {turn.content}
              </ReactMarkdown>
              {turn.isStreaming && (
                <span
                  aria-label="Streaming"
                  className="ml-0.5 inline-block h-4 w-1.5 translate-y-0.5 animate-pulse rounded-sm bg-accent"
                />
              )}
            </div>
          )}
        </div>

        {/* Clickable Source Citation Chips */}
        {hasCitations && (
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-muted">
                Sources ({turn.citations!.length})
              </span>
              <span className="h-px flex-1 bg-hairline" />
            </div>
            <div className="flex flex-wrap gap-2">
              {turn.citations!.map((citation, idx) => (
                <CitationChip
                  key={`${citation.id}-${idx}`}
                  citation={citation}
                  index={idx + 1}
                />
              ))}
            </div>
          </div>
        )}

        {/* Retrieval & Latency Telemetry */}
        {!turn.isStreaming && (turn.retrievalMs != null || turn.latencyMs != null) && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[10.5px] text-ink-muted">
            <span>{turn.mode === "vector" ? "Vector Only" : "Hybrid RRF"}</span>
            {turn.retrievalMs != null && <span>retrieval {Math.round(turn.retrievalMs)}ms</span>}
            {turn.latencyMs != null && <span>total {(turn.latencyMs / 1000).toFixed(2)}s</span>}
            {turn.maxScore != null && <span>top match {Math.round(turn.maxScore * 100)}%</span>}
          </div>
        )}
      </div>
    </div>
  );
}
