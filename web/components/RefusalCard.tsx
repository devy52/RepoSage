"use client";

import React from "react";
import { AlertTriangle, ArrowRight, ExternalLink } from "lucide-react";
import { AskResponse, Citation } from "@/lib/types";

interface RefusalCardProps {
  response: Extract<AskResponse, { kind: "refuse" }>;
  onSelectCitation: (c: Citation) => void;
  onRephrase: () => void;
}

export function RefusalCard({ response, onSelectCitation, onRephrase }: RefusalCardProps) {
  return (
    <div className="rounded-card border border-amber-200 bg-amber-50/50 p-5 shadow-sm dark:border-amber-900/60 dark:bg-amber-950/20">
      <div className="flex items-center gap-2 pb-2 text-amber-800 dark:text-amber-300 font-semibold text-sm">
        <AlertTriangle className="h-4 w-4" />
        I can't answer that with confidence from the available sources.
      </div>

      <p className="mt-1 text-sm text-gray-700 dark:text-gray-300 leading-relaxed">
        {response.reason}
      </p>

      {response.nearest.length > 0 && (
        <div className="mt-4 pt-3 border-t border-amber-200/60 dark:border-amber-900/40">
          <span className="text-xs font-semibold uppercase tracking-wider text-amber-800/80 dark:text-amber-400">
            Closest Available Documentation
          </span>
          <div className="mt-2 space-y-1.5">
            {response.nearest.map((c) => (
              <div
                key={c.chunkId}
                onClick={() => onSelectCitation(c)}
                className="flex items-center justify-between rounded-md bg-white/70 p-2 text-xs font-medium text-gray-800 hover:bg-white dark:bg-surface-cardDark/80 dark:text-gray-200 dark:hover:bg-surface-cardDark cursor-pointer transition border border-amber-100 dark:border-surface-borderDark"
              >
                <span>{c.title}</span>
                <ExternalLink className="h-3.5 w-3.5 text-gray-400" />
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="mt-4 pt-2">
        <button
          onClick={onRephrase}
          className="flex items-center gap-1.5 text-xs font-medium text-amber-800 hover:text-amber-950 dark:text-amber-300 dark:hover:text-amber-200 transition"
        >
          Rephrase question <ArrowRight className="h-3 w-3" />
        </button>
      </div>
    </div>
  );
}

