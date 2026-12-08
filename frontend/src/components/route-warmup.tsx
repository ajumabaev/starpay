"use client";

import { useEffect } from "react";

import { useAuth } from "@/components/auth-provider";
import { useLocalizedRouter } from "@/components/ui/localized-link";
import { warmRouteData } from "@/lib/warm-app-data";

const DATA_ROUTES = [
  "/",
  "/stars",
  "/premium",
  "/nfts",
  "/gifts",
  "/orders/all",
  "/tasks",
  "/referral",
  "/subscriptions",
  "/balance",
  "/inventory/owned",
] as const;

/**
 * After boot, prefetch primary SPA routes (JS) + warm API payloads for tab swaps.
 */
export function RouteWarmup() {
  const router = useLocalizedRouter();
  const { locale, user, publicConfig } = useAuth();
  const nftInventoryEnabled = Boolean(publicConfig?.nft_inventory_enabled);

  useEffect(() => {
    for (const href of DATA_ROUTES) {
      router.prefetch(href);
    }
    router.prefetch("/orders/completed");
    router.prefetch("/orders/cancelled");
    router.prefetch("/tasks/giveaways");
    router.prefetch("/profile");
    router.prefetch("/profile/promocode");
    router.prefetch("/rewards/withdraw");
    router.prefetch("/inventory/history");
    router.prefetch("/balance/incoming");
    router.prefetch("/balance/outgoing");

    const warm = () => {
      for (const href of DATA_ROUTES) {
        if (href === "/inventory/owned" && !nftInventoryEnabled) continue;
        warmRouteData(href, {
          locale,
          userId: user?.id,
          nftInventoryEnabled,
        });
      }
    };

    const ric = window.requestIdleCallback?.bind(window);
    if (ric) {
      const id = ric(warm, { timeout: 2500 });
      return () => window.cancelIdleCallback?.(id);
    }
    const t = window.setTimeout(warm, 400);
    return () => window.clearTimeout(t);
  }, [locale, router, user?.id]);

  return null;
}
