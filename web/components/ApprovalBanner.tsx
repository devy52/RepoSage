"use client";

import React from "react";
import Link from "next/link";
import { ShieldAlert, ArrowRight } from "lucide-react";

interface ApprovalBannerProps {
  pendingDraftId: string | null;
  pendingCount: number;
}

export function ApprovalBanner({ pendingDraftId, pendingCount }: ApprovalBannerProps) {
  if (pendingCount <= 0 || !pendingDraftId) {
    return null;
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="border-b border-amber-300 bg-amber-50 px-6 py-2.5 text-xs font-medium text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
    >
      <div className="mx-auto flex max-w-4xl items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-amber-700 dark:text-amber-300 shrink-0" />
          <span>
            {pendingCount} draft(s) awaiting approval before sandbox write
          </span>
        </div>
        <Link
          href={`/drafts/${pendingDraftId}`}
          className="inline-flex items-center gap-1 rounded-md bg-amber-900 px-3 py-1 text-xs font-semibold text-white hover:bg-amber-800 dark:bg-amber-400 dark:text-gray-950 dark:hover:bg-amber-300 transition"
        >
          Review &amp; Approve
          <ArrowRight className="h-3 w-3" />
        </Link>
      </div>
    </div>
  );
}
