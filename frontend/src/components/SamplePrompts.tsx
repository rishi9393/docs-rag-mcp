"use client";

import { ArrowUpRight, ShieldCheck, Layers, Zap, Globe } from "lucide-react";

const SAMPLE_QUESTIONS = [
  {
    tag: "Security",
    question: "How does OAuth2PasswordBearer work in FastAPI?",
    description: "Token URL declaration, bearer extraction, and Depends integration.",
    icon: ShieldCheck,
  },
  {
    tag: "Dependencies",
    question: "How do dependencies with yield handle cleanup?",
    description: "Setup before yield, teardown after response, and exception handling.",
    icon: Layers,
  },
  {
    tag: "Async & Tasks",
    question: "When should I use BackgroundTasks in an endpoint?",
    description: "Running post-response functions without blocking the client.",
    icon: Zap,
  },
  {
    tag: "Middleware",
    question: "How do I configure CORSMiddleware in FastAPI?",
    description: "Allowed origins, credentials, methods, and headers setup.",
    icon: Globe,
  },
] as const;

interface SamplePromptsProps {
  onSelect: (question: string) => void;
  disabled?: boolean;
}

export function SamplePrompts({ onSelect, disabled }: SamplePromptsProps) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      {SAMPLE_QUESTIONS.map((item, index) => {
        const Icon = item.icon;
        return (
          <button
            key={item.question}
            type="button"
            disabled={disabled}
            onClick={() => onSelect(item.question)}
            style={{ animationDelay: `${index * 60}ms` }}
            className="animate-fade-up group relative flex flex-col justify-between rounded-xl border border-hairline bg-surface p-4 text-left shadow-[0_1px_2px_rgba(21,23,26,0.03)] transition-all duration-200 hover:-translate-y-0.5 hover:border-accent/50 hover:shadow-[0_6px_20px_rgba(0,127,115,0.08)] disabled:pointer-events-none disabled:opacity-50"
          >
            <div>
              <div className="mb-2.5 flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-parchment px-2.5 py-0.5 font-mono text-[11px] font-medium uppercase tracking-wider text-ink-secondary">
                  <Icon className="h-3 w-3 text-accent" />
                  {item.tag}
                </span>
                <ArrowUpRight className="h-4 w-4 text-ink-muted transition-transform duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-accent" />
              </div>
              <p className="font-display text-[15px] font-semibold leading-snug text-ink">
                {item.question}
              </p>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-ink-muted">
              {item.description}
            </p>
          </button>
        );
      })}
    </div>
  );
}
