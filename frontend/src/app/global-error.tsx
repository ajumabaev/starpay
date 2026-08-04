"use client";

import { useEffect } from "react";

import { StatusPage } from "@/components/status-page";

/**
 * Root fatal boundary (replaces root layout when it crashes).
 * Keep self-contained — no providers available here.
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang="en" className="dark">
      <body
        style={{
          margin: 0,
          minHeight: "100dvh",
          background: "#080808",
          color: "#fff",
          fontFamily: "Poppins, system-ui, sans-serif",
        }}
      >
        <StatusPage kind="fatal" locale="en" onRetry={reset} />
      </body>
    </html>
  );
}
