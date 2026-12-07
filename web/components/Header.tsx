"use client";

import React from "react";
import Link from "next/link";
import { Shield, BookOpen, Sun, Moon } from "lucide-react";

interface HeaderProps {
  tenant: "community" | "maintainer";
  onTenantChange: (t: "community" | "maintainer") => void;
  isDark: boolean;
  onToggleDark: () => void;
}

export function Header({ tenant, onTenantChange, isDark, onToggleDark }: HeaderProps) {
  return (
    <header className="sticky top-0 z-30 flex items-center justify-between border-b border-gray-200 bg-white/95 px-6 py-3.5 backdrop-blur dark:border-surface-borderDark dark:bg-surface-dark/95">
      <div className="flex items-center gap-6">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-white shadow-sm">
            <BookOpen className="h-5 w-5" />
          </div>
          <div>
            <Link
              href="/"
              className="font-semibold text-lg tracking-tight text-gray-900 dark:text-white hover:text-primary transition"
            >
              RepoSage
            </Link>
            <span className="ml-2 text-xs font-mono text-primary font-medium">copilot</span>
          </div>
        </div>

        <nav aria-label="Primary navigation" className="hidden sm:flex items-center gap-1 text-xs font-medium">
          <Link
            href="/"
            className="rounded-md px-2.5 py-1.5 text-gray-600 hover:bg-gray-100 hover:text-gray-900 dark:text-gray-300 dark:hover:bg-surface-cardDark transition"
          >
            Chat
          </Link>
          <Link
            href="/eval"
            className="rounded-md px-2.5 py-1.5 text-gray-600 hover:bg-gray-100 hover:text-gray-900 dark:text-gray-300 dark:hover:bg-surface-cardDark transition"
          >
            Eval
          </Link>
        </nav>
      </div>

      <div className="flex items-center gap-4">
        {/* Tenant Switcher (ADR-007, ADR-012) */}
        <div className="flex items-center rounded-lg border border-gray-200 bg-gray-50 p-1 text-xs dark:border-surface-borderDark dark:bg-surface-cardDark">
          <button
            onClick={() => onTenantChange("community")}
            className={`rounded-md px-2.5 py-1 font-medium transition ${
              tenant === "community"
                ? "bg-white text-gray-900 shadow-sm dark:bg-primary dark:text-white"
                : "text-gray-500 hover:text-gray-900 dark:text-gray-400"
            }`}
          >
            Community
          </button>
          <button
            onClick={() => onTenantChange("maintainer")}
            className={`flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition ${
              tenant === "maintainer"
                ? "bg-white text-gray-900 shadow-sm dark:bg-primary dark:text-white"
                : "text-gray-500 hover:text-gray-900 dark:text-gray-400"
            }`}
          >
            <Shield className="h-3 w-3" />
            Maintainer
          </button>
        </div>

        {/* Role Badge */}
        <span
          className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
            tenant === "maintainer"
              ? "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-300 dark:border-amber-800"
              : "bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300 border border-teal-200 dark:border-teal-800"
          }`}
        >
          {tenant === "maintainer" ? "ACL: Public + Maintainer" : "ACL: Public only"}
        </span>

        {/* Theme toggle */}
        <button
          onClick={onToggleDark}
          className="rounded-lg p-2 text-gray-500 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-surface-cardDark"
          aria-label="Toggle dark mode"
        >
          {isDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </button>
      </div>
    </header>
  );
}

