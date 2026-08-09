"use client";

import { useEffect } from "react";

import { useLocalizedRouter } from "@/components/ui/localized-link";

/**
 * After boot, prefetch primary SPA routes so tab swaps feel instant
 * (client router cache / Link prefetch).
 */
export function RouteWarmup() {
  const router = useLocalizedRouter();

  useEffect(() => {
    router.prefetch("/");
    router.prefetch("/stars");
    router.prefetch("/premium");
    router.prefetch("/nfts");
    router.prefetch("/gifts");
    router.prefetch("/orders/all");
    router.prefetch("/orders/completed");
    router.prefetch("/orders/cancelled");
    router.prefetch("/tasks/special");
    router.prefetch("/tasks/referrals");
    router.prefetch("/tasks/buys");
    router.prefetch("/profile");
    router.prefetch("/referral");
    router.prefetch("/subscriptions");
    router.prefetch("/rewards/withdraw");
  }, [router]);

  return null;
}
