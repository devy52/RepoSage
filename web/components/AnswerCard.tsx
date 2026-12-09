"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  BookOpen,
  Code2,
  ExternalLink,
  FileText,
  Lock,
  MessageSquare,
  ShieldCheck,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { submitFeedback } from "@/lib/api";
import { AskResponse, Citation, SourceType } from "@/lib/types";

interface AnswerCardProps {
  response: Extract<AskResponse, { kind: "answer" }>;
  onSelectCitation: (c: Citation) => void;
  tenant: "community" | "maintainer";
  onDraftReply?: () => void;
}

const SOURCE_BADGE_MAP: Record<SourceType, { label: string; style: string }> = {
  doc: {
    label: "Docs",
    style: "bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300",
  },
  code_doc: {
    label: "Code",
    style: "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300",
  },
  issue: {
    label: "Issue",
    style: "bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300",
  },
  discussion: {
    label: "Discussion",
    style: "bg-purple-50 text-purple-700 dark:bg-purple-950/60 dark:text-purple-300",
  },
  triage_note: {
    label: "Triage",
    style: "bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300",
  },
};

type BlockSegment =
  | { type: "code"; lang: string; code: string }
  | { type: "markdown"; text: string };

function splitCodeFences(raw: string): BlockSegment[] {
  const segments: BlockSegment[] = [];
  const fenceRegex = /```([a-zA-Z0-9_-]*)\r?\n([\s\S]*?)```/g;
  let cursor = 0;
  let match: RegExpExecArray | null;

  while ((match = fenceRegex.exec(raw)) !== null) {
    if (match.index > cursor) {
      const preceding = raw.slice(cursor, match.index).trim();
      if (preceding) {
        segments.push({ type: "markdown", text: preceding });
      }
    }
    segments.push({
      type: "code",
      lang: (match[1] || "text").trim(),
      code: match[2].replace(/\s+$/, ""),
    });
    cursor = match.index + match[0].length;
  }

  if (cursor < raw.length) {
    const trailing = raw.slice(cursor).trim();
    if (trailing) {
      segments.push({ type: "markdown", text: trailing });
    }
  }

  return segments;
}

export function AnswerCard({
  response,
  onSelectCitation,
  tenant,
  onDraftReply,
}: AnswerCardProps) {
  const [rated, setRated] = useState<"up" | "down" | null>(null);

  const { byNumber, byChunkId, citationIndexByChunkId } = useMemo(() => {
    const all = [...response.citations, ...response.similar];
    const numMap = new Map<number, Citation>();
    const idMap = new Map<string, Citation>();
    const idxMap = new Map<string, number>();
    all.forEach((c, idx) => {
      numMap.set(c.n, c);
      idMap.set(c.chunkId, c);
      idxMap.set(c.chunkId, c.n || idx + 1);
    });
    return { byNumber: numMap, byChunkId: idMap, citationIndexByChunkId: idxMap };
  }, [response.citations, response.similar]);

  const handleFeedback = async (rating: "up" | "down") => {
    setRated(rating);
    await submitFeedback(response.traceId, rating, tenant);
  };

  // Render inline Markdown (`code`, **bold**, *italic*) and clickable citations ([1] or [chunk_id]).
  const renderInlineTokens = (line: string, keyPrefix: string): React.ReactNode[] => {
    const tokenRegex = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*|\[[a-zA-Z0-9_-]{1,64}\])/g;
    const nodes: React.ReactNode[] = [];
    let lastIndex = 0;
    let match: RegExpExecArray | null;
    let tokenIdx = 0;

    while ((match = tokenRegex.exec(line)) !== null) {
      if (match.index > lastIndex) {
        nodes.push(line.slice(lastIndex, match.index));
      }

      const token = match[0];
      const key = `${keyPrefix}-${tokenIdx++}`;

      if (token.startsWith("**") && token.endsWith("**")) {
        nodes.push(
          <strong key={key} className="font-semibold text-gray-900 dark:text-white">
            {token.slice(2, -2)}
          </strong>
        );
      } else if (token.startsWith("`") && token.endsWith("`")) {
        nodes.push(
          <code
            key={key}
            className="mx-0.5 rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[12px] text-teal-800 dark:bg-surface-borderDark/70 dark:text-teal-300"
          >
            {token.slice(1, -1)}
          </code>
        );
      } else if (token.startsWith("*") && token.endsWith("*")) {
        nodes.push(
          <em key={key} className="italic text-gray-800 dark:text-gray-200">
            {token.slice(1, -1)}
          </em>
        );
      } else if (token.startsWith("[") && token.endsWith("]")) {
        const inner = token.slice(1, -1);
        const numericMatch = /^\d+$/.test(inner);
        const resolved = numericMatch
          ? byNumber.get(parseInt(inner, 10))
          : byChunkId.get(inner);

        if (resolved) {
          const pillNumber = numericMatch
            ? parseInt(inner, 10)
            : citationIndexByChunkId.get(resolved.chunkId) ?? resolved.n;
          nodes.push(
            <button
              key={key}
              type="button"
              onClick={() => onSelectCitation(resolved)}
              className="mx-1 inline-flex items-center justify-center rounded-md bg-teal-50 px-1.5 py-0.5 font-mono text-xs font-semibold text-teal-700 ring-1 ring-inset ring-teal-200 hover:bg-teal-100 dark:bg-teal-950/60 dark:text-teal-300 dark:ring-teal-800 transition"
              title={`${resolved.title} (${resolved.url})`}
            >
              [{pillNumber}]
            </button>
          );
        } else {
          nodes.push(<span key={key}>{token}</span>);
        }
      } else {
        nodes.push(<span key={key}>{token}</span>);
      }

      lastIndex = match.index + token.length;
    }

    if (lastIndex < line.length) {
      nodes.push(line.slice(lastIndex));
    }
    return nodes;
  };

  const renderMarkdownBlock = (text: string, blockIdx: number) => {
    const lines = text.split(/\r?\n/);
    const elements: React.ReactNode[] = [];
    let listItems: { ordered: boolean; content: string }[] = [];

    const flushList = (suffix: number) => {
      if (listItems.length === 0) return;
      const isOrdered = listItems[0].ordered;
      const Tag = isOrdered ? "ol" : "ul";
      elements.push(
        <Tag
          key={`list-${blockIdx}-${suffix}`}
          className={`my-2 space-y-1.5 pl-5 text-sm text-gray-700 dark:text-gray-200 ${
            isOrdered ? "list-decimal" : "list-disc marker:text-teal-600 dark:marker:text-teal-400"
          }`}
        >
          {listItems.map((item, idx) => (
            <li key={idx} className="leading-relaxed">
              {renderInlineTokens(item.content, `li-${blockIdx}-${suffix}-${idx}`)}
            </li>
          ))}
        </Tag>
      );
      listItems = [];
    };

    lines.forEach((rawLine, lineIdx) => {
      const trimmed = rawLine.trim();
      if (!trimmed) {
        flushList(lineIdx);
        return;
      }

      const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
      if (headingMatch) {
        flushList(lineIdx);
        const level = headingMatch[1].length;
        const headingText = headingMatch[2];
        const cls =
          level <= 2
            ? "mt-3 mb-1.5 text-base font-semibold text-gray-900 dark:text-white"
            : "mt-3 mb-1 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-gray-300";
        elements.push(
          <h4 key={`hdr-${blockIdx}-${lineIdx}`} className={cls}>
            {renderInlineTokens(headingText, `hdr-${blockIdx}-${lineIdx}`)}
          </h4>
        );
        return;
      }

      const bulletMatch = trimmed.match(/^[-*]\s+(.+)$/);
      if (bulletMatch) {
        if (listItems.length > 0 && listItems[0].ordered) {
          flushList(lineIdx);
        }
        listItems.push({ ordered: false, content: bulletMatch[1] });
        return;
      }

      const orderedMatch = trimmed.match(/^\d+\.\s+(.+)$/);
      if (orderedMatch) {
        if (listItems.length > 0 && !listItems[0].ordered) {
          flushList(lineIdx);
        }
        listItems.push({ ordered: true, content: orderedMatch[1] });
        return;
      }

      flushList(lineIdx);
      elements.push(
        <p
          key={`p-${blockIdx}-${lineIdx}`}
          className="my-2 text-sm leading-relaxed text-gray-800 dark:text-gray-200 first:mt-0 last:mb-0"
        >
          {renderInlineTokens(trimmed, `p-${blockIdx}-${lineIdx}`)}
        </p>
      );
    });

    flushList(lines.length);
    return elements;
  };

  const segments = useMemo(() => splitCodeFences(response.text), [response.text]);

  return (
    <div className="rounded-card border border-gray-200 bg-white p-5 shadow-sm dark:border-surface-borderDark dark:bg-surface-cardDark">
      {/* Confidence Header */}
      <div className="flex items-center justify-between pb-3 mb-4 border-b border-gray-100 dark:border-surface-borderDark/60">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-teal-600 dark:text-teal-400" />
          <span className="text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">
            Grounded Answer
          </span>
        </div>
        <span
          className={`text-xs px-2.5 py-0.5 rounded-full font-medium ${
            response.confidence === "high"
              ? "bg-teal-50 text-teal-700 dark:bg-teal-950/50 dark:text-teal-300"
              : "bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300"
          }`}
        >
          Confidence: {response.confidence}
        </span>
      </div>

      {/* Rich Markdown + Code Answer Body */}
      <div className="space-y-3">
        {segments.map((segment, idx) =>
          segment.type === "code" ? (
            <div
              key={`code-${idx}`}
              className="overflow-hidden rounded-xl border border-gray-200 bg-slate-950 text-slate-100 dark:border-surface-borderDark"
            >
              <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 px-3 py-1.5 text-[11px] font-mono uppercase tracking-wider text-slate-400">
                <span>{segment.lang}</span>
              </div>
              <pre className="overflow-x-auto p-3.5 text-xs leading-relaxed font-mono">
                <code>{segment.code}</code>
              </pre>
            </div>
          ) : (
            <div key={`md-${idx}`}>{renderMarkdownBlock(segment.text, idx)}</div>
          )
        )}
      </div>

      {/* Primary Cited Sources Strip */}
      {response.citations.length > 0 && (
        <div className="mt-5 pt-4 border-t border-gray-100 dark:border-surface-borderDark/60">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wider">
            <BookOpen className="h-3.5 w-3.5 text-teal-600 dark:text-teal-400" />
            <span>Sources ({response.citations.length})</span>
          </div>
          <div className="mt-2.5 grid grid-cols-1 sm:grid-cols-2 gap-2">
            {response.citations.map((citation) => {
              const badge = SOURCE_BADGE_MAP[citation.sourceType] ?? SOURCE_BADGE_MAP.doc;
              return (
                <div
                  key={citation.chunkId}
                  className="flex items-start justify-between gap-2 rounded-xl border border-gray-200/80 bg-gray-50/70 p-2.5 hover:border-teal-300 hover:bg-white dark:border-surface-borderDark dark:bg-surface-dark/40 dark:hover:border-teal-700 transition"
                >
                  <button
                    type="button"
                    onClick={() => onSelectCitation(citation)}
                    className="flex-1 min-w-0 text-left"
                  >
                    <div className="flex items-center gap-1.5 mb-1">
                      <span className="inline-flex items-center rounded bg-teal-600 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
                        [{citation.n}]
                      </span>
                      <span
                        className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium ${badge.style}`}
                      >
                        {citation.sourceType === "code_doc" ? (
                          <Code2 className="h-2.5 w-2.5" />
                        ) : citation.aclLevel === "maintainer" ? (
                          <Lock className="h-2.5 w-2.5" />
                        ) : (
                          <FileText className="h-2.5 w-2.5" />
                        )}
                        {badge.label}
                      </span>
                      <span className="text-[10px] font-mono text-gray-400">
                        {citation.score.toFixed(2)}
                      </span>
                    </div>
                    <p className="truncate text-xs font-medium text-gray-800 dark:text-gray-200">
                      {citation.title}
                    </p>
                  </button>
                  {citation.url && (
                    <a
                      href={citation.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="shrink-0 rounded p-1 text-gray-400 hover:bg-gray-200/60 hover:text-gray-700 dark:hover:bg-surface-borderDark dark:hover:text-gray-200 transition"
                      title={`Open ${citation.url}`}
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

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
