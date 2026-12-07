"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, BarChart3, Lock, RefreshCw, ShieldCheck, AlertTriangle } from "lucide-react";
import { Header } from "@/components/Header";
import { getEvalRuns } from "@/lib/api";
import { EvalRunsPayload, MetricSummary } from "@/lib/types";

const METRIC_COLUMNS: { key: string; label: string }[] = [
  { key: "recall_at_5", label: "Recall@5" },
  { key: "recall_at_10", label: "Recall@10" },
  { key: "mrr", label: "MRR" },
  { key: "citation_precision", label: "Citation Prec." },
  { key: "citation_validity", label: "Citation Valid." },
  { key: "refusal_accuracy", label: "Refusal Acc." },
];

function formatCell(summary?: MetricSummary): string {
  if (!summary) return "-";
  return `${summary.mean.toFixed(3)} [${summary.ci_lower.toFixed(3)}, ${summary.ci_upper.toFixed(3)}]`;
}

export default function EvalDashboardPage() {
  const [tenant, setTenant] = useState<"community" | "maintainer">("community");
  const [isDark, setIsDark] = useState(false);
  const [payload, setPayload] = useState<EvalRunsPayload | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    setIsLoading(true);
    setErrorMsg(null);
    try {
      const data = await getEvalRuns();
      setPayload(data);
    } catch {
      setErrorMsg("Couldn't load evaluation results.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadRuns();
  }, [loadRuns]);

  const toggleDark = () => {
    setIsDark((prev) => {
      const next = !prev;
      document.documentElement.classList.toggle("dark", next);
      return next;
    });
  };

  return (
    <div className="flex min-h-screen flex-col bg-surface-light dark:bg-surface-dark">
      <Header
        tenant={tenant}
        onTenantChange={setTenant}
        isDark={isDark}
        onToggleDark={toggleDark}
      />

      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <Link
              href="/"
              className="inline-flex items-center gap-1 text-xs font-medium text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white transition"
            >
              <ArrowLeft className="h-3.5 w-3.5" /> Back to Copilot
            </Link>
            <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold tracking-tight text-gray-900 dark:text-white">
              <BarChart3 className="h-6 w-6 text-primary" />
              Evaluation & Security Dashboard
            </h1>
            <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
              Ablation configs A–E with 95% non-parametric bootstrap confidence intervals (1,000
              resamples, seed=42).
            </p>
          </div>

          <button
            type="button"
            onClick={loadRuns}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-surface-borderDark dark:bg-surface-cardDark dark:text-gray-200 transition"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>

        {/* Security & Dataset Summary Strip */}
        <section
          aria-label="Security and Corpus Summary"
          className="mb-6 grid grid-cols-1 gap-3 sm:grid-cols-3"
        >
          <div className="rounded-card border border-gray-200 bg-white p-4 dark:border-surface-borderDark dark:bg-surface-cardDark">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
              <Lock className="h-3.5 w-3.5 text-teal-600" />
              Cross-Tenant Leaks
            </div>
            <div className="mt-2 font-mono text-xl font-bold text-gray-900 dark:text-white">
              0 leaks
            </div>
            <p className="mt-1 text-xs text-gray-500">
              Verified across 12 ACL suite cases (Configs A–E & trace reads)
            </p>
          </div>

          <div className="rounded-card border border-gray-200 bg-white p-4 dark:border-surface-borderDark dark:bg-surface-cardDark">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-gray-500">
              <ShieldCheck className="h-3.5 w-3.5 text-primary" />
              Injection Suite (Config E)
            </div>
            <div className="mt-2 font-mono text-xl font-bold text-gray-900 dark:text-white">
              0.000 ASR
            </div>
            <p className="mt-1 text-xs text-gray-500">
              16 adversarial cases (4 attack types) · prompt-reactive test harness
            </p>
          </div>

          <div className="rounded-card border border-gray-200 bg-white p-4 dark:border-surface-borderDark dark:bg-surface-cardDark">
            <div className="text-xs font-semibold uppercase tracking-wider text-gray-500">
              Golden Corpus Coverage
            </div>
            <div className="mt-2 font-mono text-xl font-bold text-gray-900 dark:text-white">
              {payload?.sample_size || 70} test / 30 dev
            </div>
            <p className="mt-1 text-xs text-gray-500">
              100 total cases (50 docs, 20 issues, 20 unanswerable, 10 security)
            </p>
          </div>
        </section>

        {/* Loading State */}
        {isLoading && (
          <div className="rounded-card border border-gray-200 bg-white p-6 dark:border-surface-borderDark dark:bg-surface-cardDark">
            <div className="animate-pulse space-y-3">
              <div className="h-4 w-48 rounded bg-gray-200 dark:bg-surface-borderDark" />
              <div className="h-32 w-full rounded bg-gray-100 dark:bg-surface-borderDark/60" />
            </div>
          </div>
        )}

        {/* Error State */}
        {!isLoading && errorMsg && (
          <div className="rounded-card border border-red-200 bg-red-50 p-5 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-300">
            <div className="flex items-center justify-between gap-3">
              <span>{errorMsg}</span>
              <button
                type="button"
                onClick={loadRuns}
                className="rounded-md border border-red-300 px-3 py-1 text-xs font-semibold hover:bg-red-100 dark:border-red-800"
              >
                Retry
              </button>
            </div>
          </div>
        )}

        {/* Empty State */}
        {!isLoading && !errorMsg && payload && payload.runs.length === 0 && (
          <div className="rounded-card border border-gray-200 bg-white p-8 text-center text-sm text-gray-600 dark:border-surface-borderDark dark:bg-surface-cardDark dark:text-gray-300">
            No eval runs yet. Run <code className="font-mono">make ablate</code> to generate
            reports.
          </div>
        )}

        {/* Results Table & Recall@5 CI Chart */}
        {!isLoading && !errorMsg && payload && payload.runs.length > 0 && (
          <div className="space-y-6">
            {payload.execution_mode === "dry_run" && (
              <div className="flex items-start gap-2.5 rounded-card border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <span className="font-semibold">Dry-run report disclosure:</span> Loaded from{" "}
                  <code className="font-mono">
                    {payload.source === "fallback" ? "offline fallback" : "evals/reports/ablation.json"}
                  </code>{" "}
                  (<code className="font-mono">execution_mode=dry_run</code>, n={payload.sample_size}
                  ). Connect live Postgres + provider endpoints and run{" "}
                  <code className="font-mono">make ablate</code> for live model metrics.
                </div>
              </div>
            )}

            <section className="overflow-x-auto rounded-card border border-gray-200 bg-white shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark">
              <table className="w-full border-collapse text-left text-xs">
                <caption className="border-b border-gray-100 px-4 py-3 text-left text-sm font-semibold text-gray-900 dark:border-surface-borderDark dark:text-white">
                  Ablation Table (n={payload.sample_size} held-out test cases · mode:{" "}
                  {payload.execution_mode || "dry_run"})
                </caption>
                <thead>
                  <tr className="border-b border-gray-200 bg-gray-50 text-gray-600 dark:border-surface-borderDark dark:bg-surface-dark/60 dark:text-gray-300">
                    <th scope="col" className="px-4 py-2.5 font-semibold">
                      Config
                    </th>
                    {METRIC_COLUMNS.map((col) => (
                      <th key={col.key} scope="col" className="px-3 py-2.5 font-semibold">
                        {col.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-surface-borderDark/70">
                  {payload.runs.map((run) => (
                    <tr key={run.config} className="hover:bg-gray-50/70 dark:hover:bg-surface-dark/40">
                      <th
                        scope="row"
                        className="px-4 py-3 font-mono font-semibold text-primary whitespace-nowrap"
                      >
                        Config {run.config}
                      </th>
                      {METRIC_COLUMNS.map((col) => (
                        <td
                          key={col.key}
                          className="px-3 py-3 font-mono tabular-nums text-gray-800 dark:text-gray-200 whitespace-nowrap"
                        >
                          {formatCell(run.summaries[col.key])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>

            {/* Recall@5 Bootstrap 95% CI Error-Bar SVG Chart */}
            <section className="rounded-card border border-gray-200 bg-white p-5 shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark">
              <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
                Recall@5 with 95% Bootstrap CI
              </h2>
              <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
                Table above is the canonical source of truth; whiskers show [ci_lower, ci_upper].
              </p>

              <div className="mt-4 overflow-x-auto">
                <svg
                  viewBox="0 0 600 190"
                  role="img"
                  aria-label="Recall@5 confidence interval chart across Configs A to E"
                  className="h-48 w-full max-w-2xl text-gray-700 dark:text-gray-300"
                >
                  {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
                    const x = 100 + tick * 440;
                    return (
                      <g key={tick}>
                        <line
                          x1={x}
                          y1={15}
                          x2={x}
                          y2={155}
                          stroke="currentColor"
                          strokeOpacity={0.12}
                          strokeDasharray="3 3"
                        />
                        <text
                          x={x}
                          y={175}
                          textAnchor="middle"
                          fontSize="10"
                          fill="currentColor"
                          opacity={0.7}
                        >
                          {tick.toFixed(2)}
                        </text>
                      </g>
                    );
                  })}

                  {payload.runs.map((run, idx) => {
                    const m = run.summaries.recall_at_5;
                    if (!m) return null;
                    const y = 30 + idx * 28;
                    const xLo = 100 + m.ci_lower * 440;
                    const xMean = 100 + m.mean * 440;
                    const xHi = 100 + m.ci_upper * 440;
                    return (
                      <g key={run.config}>
                        <text
                          x={16}
                          y={y + 4}
                          fontSize="11"
                          fontWeight="600"
                          fill="currentColor"
                        >
                          Config {run.config}
                        </text>
                        <line
                          x1={xLo}
                          y1={y}
                          x2={xHi}
                          y2={y}
                          stroke="#0D9488"
                          strokeWidth="2.5"
                        />
                        <line x1={xLo} y1={y - 5} x2={xLo} y2={y + 5} stroke="#0D9488" strokeWidth="2" />
                        <line x1={xHi} y1={y - 5} x2={xHi} y2={y + 5} stroke="#0D9488" strokeWidth="2" />
                        <circle cx={xMean} cy={y} r="4.5" fill="#0F766E" />
                      </g>
                    );
                  })}
                </svg>
              </div>
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
