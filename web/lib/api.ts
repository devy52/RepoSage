import {
  AskResponse,
  Citation,
  Draft,
  EvalRunsPayload,
  TraceDetail,
  TraceLookupResult,
} from "./types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const DRAFTS_STORAGE_KEY = "reposage_drafts";
const DEFAULT_SANDBOX_REPO = "sandbox/reposage-sandbox";

function normalizeDraftBody(body: string): string {
  // Normalize line endings only so Markdown/code indentation stays hash-sensitive.
  return body.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

function canonicalizeCitedChunkIds(citedChunkIds: string[]): string[] {
  const unique = new Set<string>();
  for (const cid of citedChunkIds) {
    const trimmed = cid.trim();
    if (trimmed) unique.add(trimmed);
  }
  return Array.from(unique).sort();
}

export async function computePayloadHash(
  repo: string,
  issue: number | undefined,
  body: string,
  tenantId: string,
  citedChunkIds: string[]
): Promise<string> {
  // Key order matches Python json.dumps(..., sort_keys=True, separators=(",", ":")).
  const canonical = JSON.stringify({
    body: normalizeDraftBody(body),
    cited_chunk_ids: canonicalizeCitedChunkIds(citedChunkIds),
    issue_number: issue ?? null,
    target_repo: repo.trim(),
    tenant_id: tenantId.trim(),
  });

  if (typeof window !== "undefined" && window.crypto?.subtle) {
    const encoded = new TextEncoder().encode(canonical);
    const digest = await window.crypto.subtle.digest("SHA-256", encoded);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  }

  let acc = 0;
  for (let i = 0; i < canonical.length; i += 1) {
    acc = (acc * 31 + canonical.charCodeAt(i)) >>> 0;
  }
  return acc.toString(16).padStart(64, "0");
}

function readStoredDrafts(): Record<string, Draft> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.sessionStorage.getItem(DRAFTS_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Record<string, Draft>) : {};
  } catch {
    return {};
  }
}

function writeStoredDraft(draft: Draft): void {
  if (typeof window === "undefined") return;
  try {
    const current = readStoredDrafts();
    current[draft.id] = draft;
    window.sessionStorage.setItem(DRAFTS_STORAGE_KEY, JSON.stringify(current));
  } catch {
    // Ignore storage quota errors in sandbox UI
  }
}

export async function askQuestion(
  question: string,
  tenant: "community" | "maintainer" = "community",
  sourceFilter: "both" | "docs" | "issues" = "both"
): Promise<AskResponse> {
  try {
    const res = await fetch(`${API_BASE_URL}/v1/ask`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tenant": tenant,
      },
      body: JSON.stringify({
        question,
        source_filter: sourceFilter,
      }),
    });

    if (res.ok) {
      return await res.json();
    }
  } catch {
    // Graceful fallback for offline UI dev mode
  }

  // Simulated fallback matching UI-SPEC.md contracts
  const isRefusal =
    question.toLowerCase().includes("django") ||
    question.toLowerCase().includes("kafka") ||
    question.toLowerCase().includes("override");

  if (isRefusal) {
    return {
      kind: "refuse",
      traceId: "tr-" + Math.random().toString(36).substring(2, 9),
      reason: "This topic is outside FastAPI's official documentation and repository discussions.",
      nearest: [
        {
          n: 1,
          chunkId: "chunk-tutorial",
          title: "FastAPI Documentation Overview",
          url: "https://fastapi.tiangolo.com/tutorial/",
          sourceType: "doc",
          aclLevel: "public",
          excerpt: "FastAPI is a modern, fast web framework for building APIs with Python.",
          score: 0.35,
        },
      ],
    };
  }

  return {
    kind: "answer",
    traceId: "tr-" + Math.random().toString(36).substring(2, 9),
    text: `In FastAPI, you declare parameters with standard Python type annotations [1]. FastAPI handles request validation and generates the OpenAPI documentation automatically [2].`,
    confidence: "high",
    citations: [
      {
        n: 1,
        chunkId: "chunk-path-params",
        title: "Tutorial: Path Parameters",
        url: "https://fastapi.tiangolo.com/tutorial/path-params/",
        sourceType: "doc",
        aclLevel: "public",
        excerpt:
          "You can declare path 'parameters' or 'variables' with the same syntax used by Python format-strings.",
        score: 0.94,
      },
      {
        n: 2,
        chunkId: "chunk-response-model",
        title: "Tutorial: Response Model",
        url: "https://fastapi.tiangolo.com/tutorial/response-model/",
        sourceType: "doc",
        aclLevel: "public",
        excerpt:
          "You can declare the type used for the response by declaring the path operation decorator parameter response_model.",
        score: 0.88,
      },
    ],
    similar: [
      {
        n: 3,
        chunkId: "issue-1234",
        title: "Issue #1234: How to validate path params?",
        url: "https://github.com/fastapi/fastapi/issues/1234",
        sourceType: "issue",
        state: "closed",
        aclLevel: "public",
        excerpt: "Resolved: use annotated types or path parameter constraints.",
        score: 0.81,
      },
    ],
  };
}

export async function createDraft(
  answerText: string,
  citations: Citation[],
  tenant: "community" | "maintainer",
  issueNumber: number = 1234
): Promise<Draft> {
  try {
    const res = await fetch(`${API_BASE_URL}/v1/drafts`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tenant": tenant,
      },
      body: JSON.stringify({
        body: answerText,
        citations,
        issue_number: issueNumber,
      }),
    });

    if (res.ok) {
      const created = (await res.json()) as Draft;
      writeStoredDraft(created);
      return created;
    }
  } catch {
    // Fallback for offline UI mode
  }

  const body = `Thanks for opening this issue! Based on FastAPI's official documentation:\n\n${answerText}`;
  const payloadHash = await computePayloadHash(
    DEFAULT_SANDBOX_REPO,
    issueNumber,
    body,
    tenant,
    citations.map((c) => c.chunkId)
  );
  const draft: Draft = {
    id: "dr-" + Math.random().toString(36).substring(2, 9),
    status: "pending",
    body,
    citations,
    target: {
      repo: DEFAULT_SANDBOX_REPO,
      kind: "comment",
      issue: issueNumber,
    },
    tenantId: tenant,
    payloadHash,
  };
  writeStoredDraft(draft);
  return draft;
}

export async function getDraft(
  id: string,
  tenant: "community" | "maintainer" = "maintainer"
): Promise<Draft | null> {
  try {
    const res = await fetch(`${API_BASE_URL}/v1/drafts/${encodeURIComponent(id)}`, {
      headers: { "X-Tenant": tenant },
    });
    if (res.ok) {
      return (await res.json()) as Draft;
    }
  } catch {
    // Fallback to sessionStorage
  }

  const stored = readStoredDrafts();
  if (stored[id]) {
    return stored[id];
  }

  if (id === "demo-1") {
    const demoBody =
      "Path parameters are declared with Python type annotations [1] and validated via response_model [2].";
    const demoCitations: Citation[] = [
      {
        n: 1,
        chunkId: "chunk-path-params",
        title: "Tutorial: Path Parameters",
        url: "https://fastapi.tiangolo.com/tutorial/path-params/",
        sourceType: "doc",
        aclLevel: "public",
        excerpt: "Declare path parameters using Python format string syntax.",
        score: 0.94,
      },
    ];
    const demoHash = await computePayloadHash(
      DEFAULT_SANDBOX_REPO,
      1234,
      demoBody,
      tenant,
      demoCitations.map((c) => c.chunkId)
    );
    const demo: Draft = {
      id: "demo-1",
      status: "pending",
      body: demoBody,
      citations: demoCitations,
      target: { repo: DEFAULT_SANDBOX_REPO, kind: "comment", issue: 1234 },
      tenantId: tenant,
      payloadHash: demoHash,
    };
    writeStoredDraft(demo);
    return demo;
  }

  return null;
}

export async function saveDraftEdits(draft: Draft, newBody: string): Promise<Draft> {
  if (draft.status !== "pending") {
    return draft;
  }
  const updatedHash = await computePayloadHash(
    draft.target.repo,
    draft.target.issue,
    newBody,
    draft.tenantId,
    draft.citations.map((c) => c.chunkId)
  );
  const updated: Draft = {
    ...draft,
    body: newBody,
    payloadHash: updatedHash,
  };
  writeStoredDraft(updated);
  return updated;
}

export async function submitApprovalDecision(
  id: string,
  decision: "approved" | "rejected",
  body: string,
  payloadHash: string,
  tenant: "community" | "maintainer" = "maintainer"
): Promise<Draft> {
  try {
    const res = await fetch(`${API_BASE_URL}/v1/approvals/${encodeURIComponent(id)}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tenant": tenant,
      },
      body: JSON.stringify({
        decision,
        body,
        payload_hash: payloadHash,
      }),
    });

    if (res.ok) {
      const updated = (await res.json()) as Draft;
      writeStoredDraft(updated);
      return updated;
    }
  } catch {
    // Fallback for offline UI dev mode
  }

  const existing = await getDraft(id, tenant);
  const repo = existing?.target.repo || DEFAULT_SANDBOX_REPO;
  const issue = existing?.target.issue || 1234;

  const updated: Draft = {
    id,
    status: decision === "approved" ? "executed" : "rejected",
    body,
    citations: existing?.citations || [],
    target: { repo, kind: "comment", issue },
    tenantId: existing?.tenantId || tenant,
    payloadHash,
    resultUrl:
      decision === "approved"
        ? `https://github.com/${repo}/issues/${issue}#issuecomment-sandbox`
        : undefined,
  };
  writeStoredDraft(updated);
  return updated;
}

const OFFLINE_EVAL_FALLBACK: EvalRunsPayload = {
  timestamp: "2026-12-07T05:39:50Z",
  execution_mode: "dry_run",
  sample_size: 70,
  source: "fallback",
  runs: ["A", "B", "C", "D", "E"].map((config) => ({
    config,
    execution_mode: "dry_run",
    sample_size: 70,
    timestamp: "2026-12-07T05:39:50Z",
    summaries: {
      recall_at_5: { mean: 0.929, ci_lower: 0.886, ci_upper: 0.971, sample_size: 70 },
      recall_at_10: { mean: 0.929, ci_lower: 0.886, ci_upper: 0.971, sample_size: 70 },
      mrr: { mean: 0.7, ci_lower: 0.614, ci_upper: 0.8, sample_size: 70 },
      citation_precision: { mean: 0.3, ci_lower: 0.2, ci_upper: 0.386, sample_size: 70 },
      citation_validity: { mean: 1.0, ci_lower: 1.0, ci_upper: 1.0, sample_size: 70 },
      refusal_accuracy: { mean: 0.3, ci_lower: 0.2, ci_upper: 0.386, sample_size: 70 },
    },
  })),
};

export async function getEvalRuns(): Promise<EvalRunsPayload> {
  try {
    const res = await fetch(`${API_BASE_URL}/v1/eval/runs`);
    if (res.ok) {
      const payload = (await res.json()) as EvalRunsPayload;
      return { ...payload, source: "api" };
    }
  } catch {
    // Fallback to committed offline dry-run baseline when API is offline
  }
  return OFFLINE_EVAL_FALLBACK;
}

export async function getTrace(
  traceId: string,
  tenant: "community" | "maintainer" = "community"
): Promise<TraceLookupResult> {
  try {
    const res = await fetch(`${API_BASE_URL}/v1/traces/${encodeURIComponent(traceId)}`, {
      headers: { "X-Tenant": tenant },
    });
    if (res.ok) {
      const trace = (await res.json()) as TraceDetail;
      return { ok: true, trace };
    }
    if (res.status === 403) {
      return {
        ok: false,
        status: 403,
        message: "Access denied: this trace belongs to a higher privilege ACL tier.",
      };
    }
    if (res.status === 404) {
      return {
        ok: false,
        status: 404,
        message: "Trace not found or expired from the in-memory trace store.",
      };
    }
    return {
      ok: false,
      status: 500,
      message: `Unexpected API status (${res.status}) fetching trace.`,
    };
  } catch {
    return {
      ok: false,
      status: 404,
      message: "Backend trace service is unreachable (offline mode or trace expired).",
    };
  }
}

export async function submitFeedback(
  traceId: string,
  rating: "up" | "down",
  tenant: "community" | "maintainer" = "community",
  correction?: string
): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE_URL}/v1/feedback`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tenant": tenant,
      },
      body: JSON.stringify({
        trace_id: traceId,
        rating,
        correction: correction || null,
      }),
    });
    return res.ok;
  } catch {
    return false;
  }
}
