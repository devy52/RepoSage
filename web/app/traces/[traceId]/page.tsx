"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  Activity,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Lock,
  SearchX,
  XCircle,
} from "lucide-react";
import { Header } from "@/components/Header";
import { getTrace } from "@/lib/api";
import { TraceLookupResult } from "@/lib/types";

export default function TraceViewerPage() {
  const params = useParams<{ traceId: string }>();
  const traceId = decodeURIComponent(params?.traceId || "");

  const [tenant, setTenant] = useState<"community" | "maintainer">("community");
  const [isDark, setIsDark] = useState(false);
  const [result, setResult] = useState<TraceLookupResult | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [expandedSpans, setExpandedSpans] = useState<Record<string, boolean>>({});

  const loadTrace = useCallback(async () => {
    if (!traceId) return;
    setIsLoading(true);
    const lookup = await getTrace(traceId, tenant);
    setResult(lookup);
    setIsLoading(false);
  }, [traceId, tenant]);

  useEffect(() => {
    loadTrace();
  }, [loadTrace]);

  const toggleDark = () => {
    setIsDark((prev) => {
      const next = !prev;
      document.documentElement.classList.toggle("dark", next);
      return next;
    });
  };

  const toggleSpan = (spanId: string) => {
    setExpandedSpans((prev) => ({ ...prev, [spanId]: !prev[spanId] }));
  };

  const totalDurationMs =
    result && result.ok
      ? result.trace.spans.reduce((acc, s) => acc + (s.duration_ms || 0), 0)
      : 0;

  return (
    <div className="flex min-h-screen flex-col bg-surface-light dark:bg-surface-dark">
      <Header
        tenant={tenant}
        onTenantChange={setTenant}
        isDark={isDark}
        onToggleDark={toggleDark}
      />

      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-6">
        <div className="mb-5">
          <Link
            href="/"
            className="inline-flex items-center gap-1 text-xs font-medium text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white transition"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Copilot
          </Link>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold tracking-tight text-gray-900 dark:text-white">
            <Activity className="h-6 w-6 text-primary" />
            Execution Trace Inspector
          </h1>
          <p className="mt-0.5 font-mono text-xs text-gray-500 dark:text-gray-400">
            Trace ID: {traceId || "(none)"} · Viewing as role:{" "}
            <span className="font-semibold text-gray-800 dark:text-gray-200">{tenant}</span>
          </p>
        </div>

        {/* Loading Skeleton */}
        {isLoading && (
          <div className="rounded-card border border-gray-200 bg-white p-6 dark:border-surface-borderDark dark:bg-surface-cardDark">
            <div className="animate-pulse space-y-3">
              <div className="h-4 w-56 rounded bg-gray-200 dark:bg-surface-borderDark" />
              <div className="h-20 w-full rounded bg-gray-100 dark:bg-surface-borderDark/60" />
              <div className="h-20 w-full rounded bg-gray-100 dark:bg-surface-borderDark/60" />
            </div>
          </div>
        )}

        {/* 403 Cross-Tenant Access Denied */}
        {!isLoading && result && !result.ok && result.status === 403 && (
          <div className="rounded-card border border-amber-300 bg-amber-50 p-6 dark:border-amber-800 dark:bg-amber-950/30">
            <div className="flex items-start gap-3">
              <Lock className="mt-0.5 h-5 w-5 text-amber-700 dark:text-amber-300 shrink-0" />
              <div>
                <h2 className="text-base font-semibold text-amber-900 dark:text-amber-200">
                  403 — Trace Access Denied
                </h2>
                <p className="mt-1 text-sm text-amber-800 dark:text-amber-300">{result.message}</p>
                <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
                  Maintainer traces may reference internal ACL content and are inaccessible under the{" "}
                  <code className="font-mono">community</code> tenant role.
                </p>
                <Link
                  href="/"
                  className="mt-4 inline-flex items-center gap-1 rounded-lg bg-white px-3 py-1.5 text-xs font-medium text-gray-800 shadow-sm border border-amber-200 hover:bg-gray-50"
                >
                  Return to Copilot
                </Link>
              </div>
            </div>
          </div>
        )}

        {/* 404 Not Found / Unreachable */}
        {!isLoading && result && !result.ok && result.status !== 403 && (
          <div className="rounded-card border border-gray-200 bg-white p-6 dark:border-surface-borderDark dark:bg-surface-cardDark">
            <div className="flex items-start gap-3">
              <SearchX className="mt-0.5 h-5 w-5 text-gray-500 shrink-0" />
              <div>
                <h2 className="text-base font-semibold text-gray-900 dark:text-white">
                  Trace Unavailable ({result.status})
                </h2>
                <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">{result.message}</p>
                <Link
                  href="/"
                  className="mt-4 inline-flex items-center gap-1 rounded-lg border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-surface-borderDark dark:text-gray-200"
                >
                  Return to Copilot
                </Link>
              </div>
            </div>
          </div>
        )}

        {/* Success Trace Timeline */}
        {!isLoading && result && result.ok && (
          <div className="space-y-4">
            <section className="rounded-card border border-gray-200 bg-white p-5 shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-3 dark:border-surface-borderDark/70">
                <div className="flex items-center gap-2 text-xs">
                  <span className="rounded-full bg-teal-50 px-2.5 py-0.5 font-medium text-teal-800 dark:bg-teal-950/60 dark:text-teal-300">
                    Owner role: {result.trace.owner_role}
                  </span>
                  <span className="font-mono text-gray-500">
                    {result.trace.spans.length} spans · {totalDurationMs.toFixed(1)} ms
                  </span>
                </div>
                <span className="font-mono text-xs text-gray-400">{result.trace.started_at}</span>
              </div>
              <p className="mt-3 text-sm font-medium text-gray-900 dark:text-white">
                {result.trace.question || "(No question text recorded)"}
              </p>
            </section>

            <section aria-label="Execution spans" className="space-y-2.5">
              {result.trace.spans.map((span) => {
                const isOpen = !!expandedSpans[span.span_id];
                const pct =
                  totalDurationMs > 0
                    ? Math.max(4, Math.min(100, (span.duration_ms / totalDurationMs) * 100))
                    : 100;

                return (
                  <div
                    key={span.span_id}
                    className="rounded-card border border-gray-200 bg-white dark:border-surface-borderDark dark:bg-surface-cardDark"
                  >
                    <button
                      type="button"
                      onClick={() => toggleSpan(span.span_id)}
                      aria-expanded={isOpen}
                      className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-gray-50/70 dark:hover:bg-surface-dark/40 transition"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        {isOpen ? (
                          <ChevronDown className="h-4 w-4 text-gray-400 shrink-0" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-gray-400 shrink-0" />
                        )}
                        {span.status === "error" ? (
                          <XCircle className="h-4 w-4 text-red-500 shrink-0" />
                        ) : (
                          <CheckCircle2 className="h-4 w-4 text-teal-600 shrink-0" />
                        )}
                        <span className="font-mono text-sm font-semibold text-gray-900 dark:text-white truncate">
                          {span.name}
                        </span>
                        <span className="rounded bg-gray-100 px-2 py-0.5 font-mono text-[11px] text-gray-600 dark:bg-surface-dark dark:text-gray-300">
                          {span.as_type}
                        </span>
                      </div>

                      <div className="flex items-center gap-3 shrink-0">
                        <div className="hidden sm:block h-1.5 w-24 rounded-full bg-gray-100 dark:bg-surface-dark overflow-hidden">
                          <div
                            className="h-full rounded-full bg-primary"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <span className="font-mono text-xs tabular-nums text-gray-500">
                          {span.duration_ms.toFixed(2)} ms
                        </span>
                      </div>
                    </button>

                    {isOpen && (
                      <div className="border-t border-gray-100 px-4 py-3 text-xs space-y-3 dark:border-surface-borderDark/70">
                        <div>
                          <div className="font-semibold uppercase tracking-wider text-gray-500 mb-1">
                            Input (Redacted)
                          </div>
                          <pre className="overflow-x-auto rounded bg-gray-50 p-2.5 font-mono text-[11px] text-gray-800 dark:bg-surface-dark dark:text-gray-200">
                            {JSON.stringify(span.input_data, null, 2)}
                          </pre>
                        </div>
                        <div>
                          <div className="font-semibold uppercase tracking-wider text-gray-500 mb-1">
                            Output (Redacted)
                          </div>
                          <pre className="overflow-x-auto rounded bg-gray-50 p-2.5 font-mono text-[11px] text-gray-800 dark:bg-surface-dark dark:text-gray-200">
                            {JSON.stringify(span.output_data, null, 2)}
                          </pre>
                        </div>
                        {Object.keys(span.metadata).length > 0 && (
                          <div>
                            <div className="font-semibold uppercase tracking-wider text-gray-500 mb-1">
                              Metadata
                            </div>
                            <pre className="overflow-x-auto rounded bg-gray-50 p-2.5 font-mono text-[11px] text-gray-800 dark:bg-surface-dark dark:text-gray-200">
                              {JSON.stringify(span.metadata, null, 2)}
                            </pre>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
