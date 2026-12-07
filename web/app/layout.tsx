import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "RepoSage — FastAPI Copilot",
  description: "Cited-RAG + bounded-agent support copilot for FastAPI",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="antialiased min-h-screen flex flex-col">{children}</body>
    </html>
  );
}

