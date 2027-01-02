"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";

import { StatusPage } from "@/components/status-page";
import { reloadForChunkError } from "@/lib/chunk-reload";
import { getLocaleFromPathname } from "@/lib/i18n/locale";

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
  const pathname = usePathname();
  const locale =
    getLocaleFromPathname(pathname || (typeof window !== "undefined" ? window.location.pathname : "")) ??
    "en";

  useEffect(() => {
    if (reloadForChunkError(error)) return;
    console.error(error);
  }, [error]);

  return (
    <html lang={locale} className="dark">
      <body
        style={{
          margin: 0,
          minHeight: "100dvh",
          background: "#080808",
          color: "#fff",
          fontFamily: "Poppins, system-ui, sans-serif",
        }}
      >
        <StatusPage kind="fatal" locale={locale} onRetry={reset} />
      </body>
    </html>
  );
}
