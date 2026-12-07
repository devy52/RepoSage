"use client";

import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, ShieldCheck, X } from "lucide-react";
import { Draft } from "@/lib/types";

interface ApprovalModalProps {
  isOpen: boolean;
  draft: Draft;
  isSubmitting: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

const DOUBLE_CLICK_GUARD_MS = 1000;

export function ApprovalModal({
  isOpen,
  draft,
  isSubmitting,
  onConfirm,
  onCancel,
}: ApprovalModalProps) {
  const [confirmReady, setConfirmReady] = useState(false);
  const cancelBtnRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!isOpen) {
      setConfirmReady(false);
      return;
    }

    cancelBtnRef.current?.focus();
    const timer = window.setTimeout(() => {
      setConfirmReady(true);
    }, DOUBLE_CLICK_GUARD_MS);

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !isSubmitting) {
        onCancel();
      }
    };
    window.addEventListener("keydown", handleKeyDown);

    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen, isSubmitting, onCancel]);

  if (!isOpen) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="approval-modal-title"
    >
      <div className="w-full max-w-lg rounded-card border border-gray-200 bg-white p-6 shadow-2xl dark:border-surface-borderDark dark:bg-surface-cardDark">
        <div className="flex items-start justify-between border-b border-gray-100 pb-4 dark:border-surface-borderDark">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div>
              <h2
                id="approval-modal-title"
                className="text-base font-semibold text-gray-900 dark:text-white"
              >
                Confirm Sandbox Write Action
              </h2>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                This will create a real comment in the sandbox repo.
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onCancel}
            className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-100 dark:hover:bg-surface-borderDark disabled:opacity-40"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 dark:border-surface-borderDark dark:bg-surface-dark">
            <div className="flex items-center gap-2">
              <span className="rounded bg-teal-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-teal-800 dark:bg-teal-950 dark:text-teal-300">
                SANDBOX
              </span>
              <span className="font-mono font-medium text-gray-900 dark:text-gray-100">
                {draft.target.repo}
                {draft.target.issue ? ` #${draft.target.issue}` : ""}
              </span>
            </div>
            <span className="font-mono text-gray-500 dark:text-gray-400">
              sha256: {draft.payloadHash.slice(0, 12)}...
            </span>
          </div>

          <div>
            <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
              Final Payload Preview
            </span>
            <pre className="mt-1.5 max-h-48 overflow-y-auto whitespace-pre-wrap rounded-lg border border-gray-200 bg-gray-50 p-3 font-mono text-xs text-gray-800 dark:border-surface-borderDark dark:bg-surface-dark dark:text-gray-200">
              {draft.body}
            </pre>
          </div>
        </div>

        <div className="mt-6 flex items-center justify-end gap-3 border-t border-gray-100 pt-4 dark:border-surface-borderDark">
          <button
            ref={cancelBtnRef}
            type="button"
            disabled={isSubmitting}
            onClick={onCancel}
            className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-xs font-medium text-gray-700 hover:bg-gray-50 focus:outline-none focus:ring-2 focus:ring-primary dark:border-surface-borderDark dark:bg-surface-dark dark:text-gray-200 disabled:opacity-40"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!confirmReady || isSubmitting}
            onClick={onConfirm}
            className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-primary-dark focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-50 transition"
          >
            <ShieldCheck className="h-4 w-4" />
            {isSubmitting
              ? "Posting to sandbox..."
              : confirmReady
                ? "Confirm & Post"
                : "Reviewing payload..."}
          </button>
        </div>
      </div>
    </div>
  );
}
