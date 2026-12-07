"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Activity,
  ThumbsUp,
  ThumbsDown,
  MessageSquare,
  ExternalLink,
  ShieldCheck,
} from "lucide-react";
import { submitFeedback } from "@/lib/api";
import { AskResponse, Citation } from "@/lib/types";

interface AnswerCardProps {
  response: Extract<AskResponse, { kind: "answer" }>;
  onSelectCitation: (c: Citation) => void;
  tenant: "community" | "maintainer";
  onDraftReply?: () => void;
}

export function AnswerCard({
  response,
  onSelectCitation,
  tenant,
  onDraftReply,
}: AnswerCardProps) {
  const [rated, setRated] = useState<"up" | "down" | null>(null);

  const handleFeedback = async (rating: "up" | "down") => {
    setRated(rating);
    await submitFeedback(response.traceId, rating, tenant);
  };

  // Render text with interactive citation pills
  const renderFormattedText = (text: string) => {
    const parts = text.split(/(\[\d+\])/g);
    return parts.map((part, index) => {
      const match = part.match(/\[(\d+)\]/);
      if (match) {
        const n = parseInt(match[1], 10);
        const citation = response.citations.find((c) => c.n === n);
        return (
          <button
            key={index}
            onClick={() => citation && onSelectCitation(citation)}
            className="inline-flex items-center justify-center mx-1 px-1.5 py-0.5 rounded bg-primary/10 text-primary font-mono text-xs font-semibold hover:bg-primary/20 transition"
            title={citation?.title || `Citation [${n}]`}
          >
            [{n}]
          </button>
        );
      }
      return <span key={index}>{part}</span>;
    });
  };

  return (
    <div className="rounded-card border border-gray-200 bg-white p-5 shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark">
      {/* Confidence Header */}
      <div className="flex items-center justify-between pb-3 mb-3 border-b border-gray-100 dark:border-surface-borderDark/60">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-teal-600 dark:text-teal-400" />
          <span className="text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
            Grounded Answer
          </span>
        </div>
        <span
          className={`text-xs px-2 py-0.5 rounded-full font-medium ${
            response.confidence === "high"
              ? "bg-teal-50 text-teal-700 dark:bg-teal-950/50 dark:text-teal-300"
              : "bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300"
          }`}
        >
          Confidence: {response.confidence}
        </span>
      </div>

      {/* Answer Body */}
      <div className="text-sm leading-relaxed text-gray-800 dark:text-gray-200">
        {renderFormattedText(response.text)}
      </div>

      {/* Similar Issues / Discussions */}
      {response.similar.length > 0 && (
        <div className="mt-4 pt-3 border-t border-gray-100 dark:border-surface-borderDark/60">
          <span className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wider">
            Similar GitHub Issues & Discussions
          </span>
          <div className="mt-2 space-y-1.5">
            {response.similar.map((item) => (
              <a
                key={item.chunkId}
                href={item.url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-between rounded-md p-2 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:text-gray-300 dark:hover:bg-surface-borderDark/40 transition"
              >
                <span className="truncate">{item.title}</span>
                <ExternalLink className="h-3.5 w-3.5 text-gray-400 shrink-0 ml-2" />
              </a>
            ))}
          </div>
        </div>
      )}

      {/* Footer Actions */}
      <div className="mt-4 pt-3 flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 dark:border-surface-borderDark/60 text-xs text-gray-500">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => handleFeedback("up")}
            className={`flex items-center gap-1 rounded px-2 py-1 hover:bg-gray-100 dark:hover:bg-surface-borderDark transition ${
              rated === "up" ? "text-teal-700 font-semibold dark:text-teal-300" : ""
            }`}
          >
            <ThumbsUp className="h-3.5 w-3.5" /> {rated === "up" ? "Recorded" : "Helpful"}
          </button>
          <button
            type="button"
            onClick={() => handleFeedback("down")}
            className={`flex items-center gap-1 rounded px-2 py-1 hover:bg-gray-100 dark:hover:bg-surface-borderDark transition ${
              rated === "down" ? "text-amber-700 font-semibold dark:text-amber-300" : ""
            }`}
          >
            <ThumbsDown className="h-3.5 w-3.5" /> {rated === "down" ? "Reported" : "Report Issue"}
          </button>
          <Link
            href={`/traces/${encodeURIComponent(response.traceId)}`}
            className="flex items-center gap-1 rounded px-2 py-1 hover:bg-gray-100 dark:hover:bg-surface-borderDark text-gray-600 dark:text-gray-300 transition"
          >
            <Activity className="h-3.5 w-3.5" /> View trace
          </Link>
        </div>

        {tenant === "maintainer" && (
          <button
            type="button"
            onClick={onDraftReply}
            className="flex items-center gap-1.5 rounded-lg bg-teal-50 px-2.5 py-1 font-medium text-teal-800 hover:bg-teal-100 dark:bg-teal-950/60 dark:text-teal-300 transition"
          >
            <MessageSquare className="h-3.5 w-3.5" />
            Draft Maintainer Reply
          </button>
        )}
      </div>
    </div>
  );
}

