"use client";

import React from "react";
import { X, ExternalLink, Lock, CheckCircle } from "lucide-react";
import { Citation } from "@/lib/types";

interface CitationDrawerProps {
  citation: Citation | null;
  onClose: () => void;
}

export function CitationDrawer({ citation, onClose }: CitationDrawerProps) {
  if (!citation) return null;

  return (
    <aside className="fixed inset-y-0 right-0 z-40 w-full sm:w-96 border-l border-gray-200 bg-white p-6 shadow-xl dark:border-surface-borderDark dark:bg-surface-dark flex flex-col justify-between">
      <div>
        <div className="flex items-center justify-between pb-4 border-b border-gray-100 dark:border-surface-borderDark">
          <div className="flex items-center gap-2">
            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">
              [{citation.n}]
            </span>
            <span className="text-xs uppercase font-mono tracking-wider text-gray-500 dark:text-gray-400">
              {citation.sourceType}
            </span>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-gray-400 hover:bg-gray-100 dark:hover:bg-surface-cardDark"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-4">
          <div>
            <h3 className="font-semibold text-base text-gray-900 dark:text-white leading-snug">
              {citation.title}
            </h3>
            <div className="mt-1 flex items-center gap-2 text-xs text-gray-500 dark:text-gray-400">
              <span className="font-mono">Score: {(citation.score * 100).toFixed(0)}%</span>
              <span>•</span>
              <span className="flex items-center gap-1">
                {citation.aclLevel === "maintainer" ? (
                  <>
                    <Lock className="h-3 w-3 text-amber-500" /> Maintainer-only
                  </>
                ) : (
                  <>
                    <CheckCircle className="h-3 w-3 text-teal-500" /> Public
                  </>
                )}
              </span>
            </div>
          </div>

          <div className="rounded-lg border border-gray-200 bg-gray-50/70 p-3.5 dark:border-surface-borderDark dark:bg-surface-cardDark/50">
            <span className="text-xs font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500">
              Retrieved Passage
            </span>
            <p className="mt-1.5 font-mono text-xs leading-relaxed text-gray-700 dark:text-gray-300">
              "{citation.excerpt}"
            </p>
          </div>
        </div>
      </div>

      <div className="pt-4 border-t border-gray-100 dark:border-surface-borderDark">
        <a
          href={citation.url}
          target="_blank"
          rel="noopener noreferrer"
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-medium text-white shadow-sm hover:bg-primary-dark transition"
        >
          Open Official Source
          <ExternalLink className="h-4 w-4" />
        </a>
      </div>
    </aside>
  );
}

