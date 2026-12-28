import type {
  ChatHistoryItem,
  DoneEventPayload,
  EvalResults,
  HealthResponse,
  RetrievalMode,
  SourcesEventPayload,
  SourcesResponse,
} from "./types";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

export class RateLimitError extends Error {
  readonly retryAfterSeconds: number;

  constructor(message: string, retryAfterSeconds: number) {
    super(message);
    this.name = "RateLimitError";
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export interface StreamChatCallbacks {
  onSources: (payload: SourcesEventPayload) => void;
  onDelta: (text: string) => void;
  onDone: (payload: DoneEventPayload) => void;
  onError: (message: string) => void;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE}/api/health`, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Health check failed (${res.status})`);
  }
  return (await res.json()) as HealthResponse;
}

export async function fetchSources(): Promise<SourcesResponse> {
  const res = await fetch(`${API_BASE}/api/sources`, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Could not load indexed sources (${res.status})`);
  }
  return (await res.json()) as SourcesResponse;
}

export async function fetchEvals(): Promise<EvalResults> {
  const res = await fetch(`${API_BASE}/api/evals`, { cache: "no-store" });
  if (!res.ok) {
    let detail = `Could not load evaluation results (${res.status}).`;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      // Ignore non-JSON body
    }
    throw new Error(detail);
  }
  return (await res.json()) as EvalResults;
}

/**
 * Consume the FastAPI Server-Sent Events (SSE) stream from POST /api/chat.
 * Supports cancellation via AbortSignal and surfaces HTTP 429 Retry-After cleanly.
 */
export async function streamChat(
  params: {
    question: string;
    mode: RetrievalMode;
    history: ChatHistoryItem[];
    topK?: number;
    signal?: AbortSignal;
  },
  callbacks: StreamChatCallbacks
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question: params.question,
      mode: params.mode,
      top_k: params.topK ?? 5,
      history: params.history.slice(-6),
    }),
    signal: params.signal,
  });

  if (res.status === 429) {
    const headerRetry = Number.parseInt(res.headers.get("Retry-After") || "30", 10);
    const retrySeconds = Number.isFinite(headerRetry) && headerRetry > 0 ? headerRetry : 30;
    let detail = `Too many requests. Please wait ${retrySeconds}s before asking again.`;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      // Ignore non-JSON error body
    }
    throw new RateLimitError(detail, retrySeconds);
  }

  if (!res.ok || !res.body) {
    let message = `Request failed (${res.status}). Is the backend running?`;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) message = json.detail;
    } catch {
      // Ignore non-JSON error body
    }
    throw new Error(message);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatchBlock = (rawBlock: string) => {
    const block = rawBlock.trim();
    if (!block) return;

    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }

    if (dataLines.length === 0) return;
    const rawData = dataLines.join("\n");

    let parsed: unknown;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      return;
    }

    if (eventName === "sources") {
      callbacks.onSources(parsed as SourcesEventPayload);
    } else if (eventName === "delta") {
      const payload = parsed as { text?: string };
      if (payload.text) callbacks.onDelta(payload.text);
    } else if (eventName === "done") {
      callbacks.onDone(parsed as DoneEventPayload);
    } else if (eventName === "error") {
      const payload = parsed as { message?: string };
      callbacks.onError(payload.message || "Answer generation failed.");
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? "";

    for (const part of parts) {
      dispatchBlock(part);
    }
  }

  if (buffer.trim()) {
    dispatchBlock(buffer);
  }
}

export function isSafeHttpUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}
