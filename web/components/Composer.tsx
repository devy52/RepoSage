"use client";

import React, { useState, useRef, useEffect } from "react";
import { Send, Book, MessageSquare, Layers } from "lucide-react";

interface ComposerProps {
  onSend: (text: string, filter: "both" | "docs" | "issues") => void;
  isLoading: boolean;
}

export function Composer({ onSend, isLoading }: ComposerProps) {
  const [input, setInput] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"both" | "docs" | "issues">("both");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const MAX_CHARS = 2000;
  const WARN_CHARS = 1800;

  const handleSubmit = (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!input.trim() || isLoading) return;
    onSend(input.trim(), sourceFilter);
    setInput("");
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  return (
    <div className="border-t border-gray-200 bg-white p-4 dark:border-surface-borderDark dark:bg-surface-dark">
      <div className="mx-auto max-w-4xl space-y-3">
        {/* Source Filter Chips */}
        <div className="flex items-center gap-2">
          <span className="text-xs text-gray-400 font-medium mr-1">Sources:</span>
          <button
            type="button"
            onClick={() => setSourceFilter("both")}
            className={`flex items-center gap-1.5 rounded-chip px-3 py-1 text-xs font-medium transition ${
              sourceFilter === "both"
                ? "bg-primary text-white"
                : "bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-surface-cardDark dark:text-gray-300"
            }`}
          >
            <Layers className="h-3 w-3" /> Both
          </button>
          <button
            type="button"
            onClick={() => setSourceFilter("docs")}
            className={`flex items-center gap-1.5 rounded-chip px-3 py-1 text-xs font-medium transition ${
              sourceFilter === "docs"
                ? "bg-primary text-white"
                : "bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-surface-cardDark dark:text-gray-300"
            }`}
          >
            <Book className="h-3 w-3" /> Docs
          </button>
          <button
            type="button"
            onClick={() => setSourceFilter("issues")}
            className={`flex items-center gap-1.5 rounded-chip px-3 py-1 text-xs font-medium transition ${
              sourceFilter === "issues"
                ? "bg-primary text-white"
                : "bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-surface-cardDark dark:text-gray-300"
            }`}
          >
            <MessageSquare className="h-3 w-3" /> Issues
          </button>
        </div>

        {/* Text Input Area */}
        <form onSubmit={handleSubmit} className="relative flex items-end gap-2">
          <textarea
            ref={textareaRef}
            rows={2}
            value={input}
            maxLength={MAX_CHARS}
            disabled={isLoading}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask a technical question about FastAPI..."
            className="w-full resize-none rounded-xl border border-gray-300 bg-white px-4 py-3 text-sm text-gray-900 focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary dark:border-surface-borderDark dark:bg-surface-cardDark dark:text-white dark:focus:border-primary disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={!input.trim() || isLoading}
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary text-white shadow-sm hover:bg-primary-dark transition disabled:opacity-40"
            aria-label="Send message"
          >
            <Send className="h-4 w-4" />
          </button>
        </form>

        {/* Character Count */}
        {input.length >= WARN_CHARS && (
          <div className="text-right text-xs text-gray-400">
            {input.length}/{MAX_CHARS}
          </div>
        )}
      </div>
    </div>
  );
}

