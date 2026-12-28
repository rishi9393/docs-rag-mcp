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

export interface EvalModeSummary {
  hit_rate_at_5: number;
  hits: number;
  total: number;
  mrr_at_5: number;
  avg_latency_ms: number;
  median_latency_ms: number;
  p95_latency_ms: number;
  avg_faithfulness: number | null;
  avg_context_recall: number | null;
}

export interface EvalModeQuestionResult {
  hit: boolean;
  rank: number | null;
  rr: number;
  latency_ms: number;
  top_cosine: number;
  top_urls: string[];
  faithfulness: number | null;
  context_recall: number | null;
}

export interface EvalQuestionRow {
  id: string;
  category: string;
  question: string;
  expected_urls: string[];
  winner: "hybrid" | "vector" | "tie";
  vector: EvalModeQuestionResult;
  hybrid: EvalModeQuestionResult;
}

export interface EvalResults {
  generated_at: string;
  doc_set: string;
  doc_version: string;
  embedding_model: string;
  llm_model: string;
  top_k: number;
  judge_enabled: boolean;
  total_questions: number;
  summary: {
    vector: EvalModeSummary;
    hybrid: EvalModeSummary;
    delta_hybrid_minus_vector: {
      hit_rate_at_5: number | null;
      mrr_at_5: number | null;
      avg_latency_ms: number | null;
      avg_faithfulness: number | null;
      avg_context_recall: number | null;
    };
    wins: {
      hybrid: number;
      vector: number;
      tie: number;
    };
  };
  questions: EvalQuestionRow[];
}
