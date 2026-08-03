"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/**
 * After boot, prefetch primary SPA routes so Home ↔ Orders swaps feel instant
 * (client router cache / Link prefetch).
 */
export function RouteWarmup() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.prefetch("/");
    router.prefetch("/orders");
  }, [router]);

  return null;
}
