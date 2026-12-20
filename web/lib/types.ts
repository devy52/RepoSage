/**
 * RepoSage UI Types (UI-SPEC.md)
 */

export type SourceType = "doc" | "issue" | "discussion" | "code_doc" | "triage_note";
export type ACLLevel = "public" | "maintainer";
export type Confidence = "high" | "medium" | "low";

export interface Citation {
  n: number;
  chunkId: string;
  title: string;
  url: string;
  sourceType: SourceType;
  state?: "open" | "closed";
  aclLevel: ACLLevel;
  excerpt: string;
  score: number;
}

export type AskResponse =
  | {
      kind: "answer";
      traceId: string;
      text: string;
      citations: Citation[];
      similar: Citation[];
      confidence: Confidence;
    }
  | {
      kind: "clarify";
      traceId: string;
      question: string;
      options?: string[];
    }
  | {
      kind: "refuse";
      traceId: string;
      reason: string;
      nearest: Citation[];
    };

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  response?: AskResponse;
  timestamp: string;
}

export type DraftStatus = "pending" | "approved" | "rejected" | "executed" | "failed";

export interface Draft {
  id: string;
  status: DraftStatus;
  body: string;
  citations: Citation[];
  target: { repo: string; kind: "comment"; issue?: number };
  tenantId: string;
  payloadHash: string;
  resultUrl?: string;
  errorReason?: string;
}

export interface MetricSummary {
  mean: number;
  ci_lower: number;
  ci_upper: number;
  sample_size: number;
}

export interface EvalRunSummary {
  config: string;
  execution_mode: string;
  sample_size: number;
  timestamp: string;
  summaries: Record<string, MetricSummary>;
}

export interface EvalRunsPayload {
  timestamp?: string | null;
  execution_mode?: string | null;
  sample_size: number;
  runs: EvalRunSummary[];
  source?: "api" | "fallback";
}

export interface TraceSpan {
  span_id: string;
  name: string;
  as_type: string;
  started_at: string;
  duration_ms: number;
  status: string;
  input_data: Record<string, unknown>;
  output_data: Record<string, unknown>;
  metadata: Record<string, unknown>;
}

export interface TraceDetail {
  trace_id: string;
  owner_role: string;
  question: string;
  started_at: string;
  metadata: Record<string, unknown>;
  spans: TraceSpan[];
}

export type TraceLookupResult =
  | { ok: true; trace: TraceDetail }
  | { ok: false; status: 403 | 404 | 500; message: string };


