"use client";

import { useEffect } from "react";

import { StatusPage } from "@/components/status-page";
import { useClientLocale } from "@/lib/use-client-locale";

/** Route-level fatal UI — “Something went wrong”. */
export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const { locale, ready } = useClientLocale();

  useEffect(() => {
    console.error(error);
  }, [error]);

  return <StatusPage kind="fatal" locale={ready ? locale : "en"} onRetry={reset} />;
}
