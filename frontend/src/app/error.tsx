"use client";

import { useEffect } from "react";

import { StatusPage } from "@/components/status-page";
import { reloadForChunkError } from "@/lib/chunk-reload";
import { useClientLocale } from "@/lib/use-client-locale";

/** Route-level fatal UI — “Something went wrong”. */
export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const { locale } = useClientLocale();

  useEffect(() => {
    if (reloadForChunkError(error)) return;
    console.error(error);
  }, [error]);

  return <StatusPage kind="fatal" locale={locale} onRetry={reset} />;
}
