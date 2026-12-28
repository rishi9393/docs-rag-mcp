"use client";

import { ExternalLink } from "lucide-react";
import { isSafeHttpUrl } from "@/lib/api";
import type { Citation } from "@/lib/types";

interface CitationChipProps {
  citation: Citation;
  index: number;
}

export function CitationChip({ citation, index }: CitationChipProps) {
  const safeUrl = isSafeHttpUrl(citation.url) ? citation.url : undefined;
  const similarityPct = Math.round(citation.cosine_similarity * 100);
  const label = citation.title.replace(/`/g, "");
  const section = citation.section.replace(/`/g, "");

  const content = (
    <>
      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md bg-accent-soft font-mono text-[11px] font-semibold text-accent-ink">
        {index}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-xs font-medium text-ink">
          {label}
        </span>
        <span className="block truncate font-mono text-[10px] text-ink-muted">
          {section}
        </span>
      </span>
      <span className="flex shrink-0 items-center gap-1 font-mono text-[10px] font-medium text-accent-ink">
        {similarityPct}%
        <ExternalLink className="h-3 w-3 opacity-60 transition-opacity group-hover:opacity-100" />
      </span>
    </>
  );

  const sharedClasses =
    "group flex max-w-full items-center gap-2.5 rounded-lg border border-hairline bg-surface px-2.5 py-2 transition-all duration-150 hover:border-accent/50 hover:bg-accent-soft/40 sm:max-w-[300px]";

  if (!safeUrl) {
    return <div className={sharedClasses}>{content}</div>;
  }

  return (
    <a
      href={safeUrl}
      target="_blank"
      rel="noopener noreferrer"
      title={`${label} — ${section} (cosine: ${citation.cosine_similarity.toFixed(3)}${
        citation.rrf_score != null ? `, rrf: ${citation.rrf_score.toFixed(4)}` : ""
      })`}
      className={sharedClasses}
    >
      {content}
    </a>
  );
}
