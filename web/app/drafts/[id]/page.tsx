"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  CheckCircle2,
  ExternalLink,
  Eye,
  Lock,
  Pencil,
  Save,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { Header } from "@/components/Header";
import { ApprovalModal } from "@/components/ApprovalModal";
import {
  computePayloadHash,
  getDraft,
  saveDraftEdits,
  submitApprovalDecision,
} from "@/lib/api";
import { Draft } from "@/lib/types";

export default function DraftReviewPage() {
  const params = useParams<{ id: string }>();
  const draftId = params?.id || "";

  const [tenant, setTenant] = useState<"community" | "maintainer">("maintainer");
  const [isDark, setIsDark] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [draftBody, setDraftBody] = useState("");
  const [liveHash, setLiveHash] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [isPreview, setIsPreview] = useState(false);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [saveFeedback, setSaveFeedback] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      setIsLoading(true);
      const found = await getDraft(draftId, tenant);
      if (!active) return;
      if (found) {
        setDraft(found);
        setDraftBody(found.body);
        setLiveHash(found.payloadHash);
      } else {
        setDraft(null);
      }
      setIsLoading(false);
    }
    if (draftId) {
      load();
    }
    return () => {
      active = false;
    };
  }, [draftId, tenant]);

  useEffect(() => {
    if (!draft) return;
    let cancelled = false;
    computePayloadHash(
      draft.target.repo,
      draft.target.issue,
      draftBody,
      draft.tenantId,
      draft.citations.map((c) => c.chunkId)
    ).then((h) => {
      if (!cancelled) setLiveHash(h);
    });
    return () => {
      cancelled = true;
    };
  }, [draft, draftBody]);

  const toggleDark = () => {
    setIsDark((prev) => {
      const next = !prev;
      document.documentElement.classList.toggle("dark", next);
      return next;
    });
  };

  const handleSaveEdits = async () => {
    if (!draft || draft.status !== "pending") return;
    const updated = await saveDraftEdits(draft, draftBody);
    setDraft(updated);
    setLiveHash(updated.payloadHash);
    setSaveFeedback("Draft edits saved and payload hash updated.");
    window.setTimeout(() => setSaveFeedback(null), 2500);
  };

  const handleReject = async () => {
    if (!draft || draft.status !== "pending") return;
    setIsSubmitting(true);
    const updated = await submitApprovalDecision(
      draft.id,
      "rejected",
      draftBody,
      liveHash,
      tenant
    );
    setDraft(updated);
    setIsSubmitting(false);
  };

  const handleConfirmApprove = async () => {
    if (!draft || draft.status !== "pending") return;
    setIsSubmitting(true);
    const saved = await saveDraftEdits(draft, draftBody);
    const updated = await submitApprovalDecision(
      saved.id,
      "approved",
      saved.body,
      saved.payloadHash,
      tenant
    );
    setDraft(updated);
    setIsSubmitting(false);
    setIsModalOpen(false);
  };

  const isPending = draft?.status === "pending";
  const hasUnsavedChanges = Boolean(draft && draftBody !== draft.body);
  const canMaintainerAct = tenant === "maintainer" && isPending;

  return (
    <div className={`flex flex-col min-h-screen ${isDark ? "dark" : ""}`}>
      <Header
        tenant={tenant}
        onTenantChange={setTenant}
        isDark={isDark}
        onToggleDark={toggleDark}
      />

      <main className="flex-1 px-4 py-8">
        <div className="mx-auto max-w-5xl space-y-6">
          <div className="flex items-center justify-between">
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 text-xs font-medium text-gray-600 hover:text-primary dark:text-gray-400"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Chat
            </Link>
            {draft && (
              <span className="font-mono text-xs text-gray-500 dark:text-gray-400">
                Draft ID: {draft.id}
              </span>
            )}
          </div>

          {isLoading ? (
            <div className="rounded-card border border-gray-200 bg-white p-8 text-sm text-gray-500 dark:border-surface-borderDark dark:bg-surface-cardDark">
              Loading draft payload...
            </div>
          ) : !draft ? (
            <div className="rounded-card border border-gray-200 bg-white p-8 text-center space-y-3 dark:border-surface-borderDark dark:bg-surface-cardDark">
              <p className="text-sm font-medium text-gray-900 dark:text-white">
                Draft not found
              </p>
              <Link
                href="/"
                className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
              >
                Return to RepoSage Chat
              </Link>
            </div>
          ) : (
            <>
              {tenant !== "maintainer" && (
                <div className="flex items-center gap-2 rounded-card border border-amber-300 bg-amber-50 p-4 text-xs font-medium text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                  <Lock className="h-4 w-4 shrink-0" />
                  Switch to Maintainer role in the header to approve or reject external sandbox writes.
                </div>
              )}

              {draft.status === "executed" && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-teal-300 bg-teal-50 p-4 text-xs text-teal-900 dark:border-teal-800 dark:bg-teal-950/50 dark:text-teal-200">
                  <div className="flex items-center gap-2 font-medium">
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                    Approved and posted to sandbox repository. Editing is locked.
                  </div>
                  {draft.resultUrl && (
                    <a
                      href={draft.resultUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-semibold underline"
                    >
                      View sandbox comment
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
              )}

              {draft.status === "rejected" && (
                <div className="flex items-center gap-2 rounded-card border border-gray-300 bg-gray-100 p-4 text-xs font-medium text-gray-800 dark:border-surface-borderDark dark:bg-surface-cardDark dark:text-gray-300">
                  <XCircle className="h-4 w-4 shrink-0 text-gray-500" />
                  Draft rejected. No external write was executed.
                </div>
              )}

              {draft.status === "failed" && (
                <div className="flex items-center justify-between gap-3 rounded-card border border-red-300 bg-red-50 p-4 text-xs font-medium text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200">
                  <span>
                    Sandbox post failed: {draft.errorReason || "Unknown error"}
                  </span>
                </div>
              )}

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
                {/* Left 2 columns: Editable Draft / Preview */}
                <div className="lg:col-span-2 rounded-card border border-gray-200 bg-white p-5 shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark space-y-4">
                  <div className="flex items-center justify-between border-b border-gray-100 pb-3 dark:border-surface-borderDark">
                    <h1 className="text-base font-semibold text-gray-900 dark:text-white">
                      Maintainer Draft Review
                    </h1>
                    <div className="flex items-center rounded-lg border border-gray-200 bg-gray-50 p-0.5 text-xs dark:border-surface-borderDark dark:bg-surface-dark">
                      <button
                        type="button"
                        onClick={() => setIsPreview(false)}
                        className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium ${
                          !isPreview
                            ? "bg-white text-gray-900 shadow-sm dark:bg-primary dark:text-white"
                            : "text-gray-500 dark:text-gray-400"
                        }`}
                      >
                        <Pencil className="h-3 w-3" />
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => setIsPreview(true)}
                        className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium ${
                          isPreview
                            ? "bg-white text-gray-900 shadow-sm dark:bg-primary dark:text-white"
                            : "text-gray-500 dark:text-gray-400"
                        }`}
                      >
                        <Eye className="h-3 w-3" />
                        Preview
                      </button>
                    </div>
                  </div>

                  {isPreview ? (
                    <div className="min-h-56 whitespace-pre-wrap rounded-lg border border-gray-200 bg-gray-50 p-4 text-sm leading-relaxed text-gray-800 dark:border-surface-borderDark dark:bg-surface-dark dark:text-gray-200">
                      {draftBody}
                    </div>
                  ) : (
                    <textarea
                      rows={10}
                      value={draftBody}
                      disabled={!isPending}
                      onChange={(e) => setDraftBody(e.target.value)}
                      aria-label="Draft reply text"
                      className="w-full rounded-lg border border-gray-300 bg-white p-3 font-mono text-xs leading-relaxed text-gray-900 focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary dark:border-surface-borderDark dark:bg-surface-dark dark:text-gray-100 disabled:opacity-60"
                    />
                  )}

                  {saveFeedback && (
                    <p className="text-xs font-medium text-teal-700 dark:text-teal-300">
                      {saveFeedback}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-gray-100 pt-4 dark:border-surface-borderDark">
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={!canMaintainerAct || !hasUnsavedChanges}
                        onClick={handleSaveEdits}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-surface-borderDark dark:bg-surface-dark dark:text-gray-200 disabled:opacity-40 transition"
                      >
                        <Save className="h-3.5 w-3.5" />
                        Save edits
                      </button>
                      <button
                        type="button"
                        disabled={!canMaintainerAct || isSubmitting}
                        onClick={handleReject}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 hover:bg-red-100 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300 disabled:opacity-40 transition"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    </div>

                    <button
                      type="button"
                      disabled={!canMaintainerAct || isSubmitting}
                      onClick={() => setIsModalOpen(true)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-primary-dark disabled:opacity-40 transition"
                    >
                      <ShieldCheck className="h-4 w-4" />
                      Approve &amp; post to sandbox
                    </button>
                  </div>
                </div>

                {/* Right column: Target Sandbox & Citations */}
                <div className="space-y-4">
                  <section className="rounded-card border border-gray-200 bg-white p-4 shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark space-y-2.5 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                        Target Repository
                      </span>
                      <span className="rounded bg-teal-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-teal-800 dark:bg-teal-950 dark:text-teal-300">
                        SANDBOX
                      </span>
                    </div>
                    <p className="font-mono font-medium text-gray-900 dark:text-gray-100">
                      {draft.target.repo}
                    </p>
                    <p className="text-gray-600 dark:text-gray-400">
                      Action: {draft.target.kind}
                      {draft.target.issue ? ` on issue #${draft.target.issue}` : ""}
                    </p>
                    <div className="pt-2 border-t border-gray-100 dark:border-surface-borderDark">
                      <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                        Payload SHA-256
                      </span>
                      <p className="mt-0.5 break-all font-mono text-[11px] text-gray-600 dark:text-gray-300">
                        {liveHash}
                      </p>
                    </div>
                  </section>

                  <section className="rounded-card border border-gray-200 bg-white p-4 shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark space-y-2.5">
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                      Citations Used ({draft.citations.length})
                    </h2>
                    {draft.citations.length === 0 ? (
                      <p className="text-xs text-gray-500">No citations attached.</p>
                    ) : (
                      <ul className="space-y-2">
                        {draft.citations.map((c) => (
                          <li
                            key={c.chunkId}
                            className="rounded-lg border border-gray-100 bg-gray-50 p-2.5 text-xs dark:border-surface-borderDark dark:bg-surface-dark"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium text-gray-900 dark:text-gray-100 truncate">
                                [{c.n}] {c.title}
                              </span>
                              <a
                                href={c.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="text-primary hover:underline shrink-0"
                                aria-label={`Open source ${c.n}`}
                              >
                                <ExternalLink className="h-3.5 w-3.5" />
                              </a>
                            </div>
                            <p className="mt-1 line-clamp-2 font-mono text-[11px] text-gray-500 dark:text-gray-400">
                              {c.excerpt}
                            </p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </section>
                </div>
              </div>
            </>
          )}
        </div>
      </main>

      {draft && (
        <ApprovalModal
          isOpen={isModalOpen}
          draft={{ ...draft, body: draftBody, payloadHash: liveHash }}
          isSubmitting={isSubmitting}
          onConfirm={handleConfirmApprove}
          onCancel={() => setIsModalOpen(false)}
        />
      )}
    </div>
  );
}
