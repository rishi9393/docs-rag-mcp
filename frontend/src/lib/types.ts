export type RetrievalMode = "hybrid" | "vector";

export interface Citation {
  id: number;
  title: string;
  section: string;
  url: string;
  cosine_similarity: number;
  rrf_score?: number | null;
}

export interface ChatHistoryItem {
  role: "user" | "assistant";
  content: string;
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  mode?: RetrievalMode;
  retrievalMs?: number;
  latencyMs?: number;
  maxScore?: number;
  notFound?: boolean;
  isStreaming?: boolean;
  error?: string;
}

export interface SourceItem {
  url: string;
  title: string;
  doc_set: string;
  doc_version: string;
  chunk_count: number;
  sections: string[];
}

export interface SourcesResponse {
  doc_set: string;
  doc_version: string;
  total_docs: number;
  total_chunks: number;
  sources: SourceItem[];
}

export interface HealthResponse {
  status: "ok" | "degraded";
  database: "connected" | "error";
  llm_provider: string;
  llm_model: string;
  embedding_model: string;
  indexed_chunks?: number | null;
  detail?: string | null;
}

export interface SourcesEventPayload {
  mode: RetrievalMode;
  retrieval_ms: number;
  max_score: number;
  not_found: boolean;
  citations: Citation[];
}

export interface DoneEventPayload {
  not_found: boolean;
  latency_ms: number;
}
