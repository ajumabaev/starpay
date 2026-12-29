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

const EXTRA_PREFETCH = [
  "/orders/completed",
  "/orders/cancelled",
  "/tasks/giveaways",
  "/profile",
  "/profile/promocode",
  "/rewards/withdraw",
  "/inventory/history",
  "/balance/incoming",
  "/balance/outgoing",
] as const;

/** Let the open page finish painting and authenticating, then warm two routes at a time. */
const WAVE_SIZE = 2;
const WAVE_GAP_MS = 500;
const START_MS = 2500;

/**
 * Same boot prefetch as before (JS routes + API payloads for tab swaps).
 * A single burst of these requests drops the browser HTTP/3 connection,
 * so they run in short waves instead of all at once.
 */
export function RouteWarmup() {
  const router = useLocalizedRouter();
  const { locale, user, publicConfig } = useAuth();
  const nftInventoryEnabled = Boolean(publicConfig?.nft_inventory_enabled);

  useEffect(() => {
    const timers: number[] = [];
    const queue: Array<() => void> = [];

    for (const href of DATA_ROUTES) {
      queue.push(() => {
        router.prefetch(href);
      });
    }
    for (const href of EXTRA_PREFETCH) {
      queue.push(() => {
        router.prefetch(href);
      });
    }
    for (const href of DATA_ROUTES) {
      queue.push(() => {
        if (href === "/inventory/owned" && !nftInventoryEnabled) return;
        warmRouteData(href, {
          locale,
          userId: user?.id,
          nftInventoryEnabled,
        });
      });
    }

    for (let index = 0; index < queue.length; index += WAVE_SIZE) {
      const batch = queue.slice(index, index + WAVE_SIZE);
      const delay = START_MS + (index / WAVE_SIZE) * WAVE_GAP_MS;
      timers.push(
        window.setTimeout(() => {
          for (const run of batch) run();
        }, delay),
      );
    }

    return () => {
      for (const id of timers) window.clearTimeout(id);
    };
  }, [locale, nftInventoryEnabled, router, user?.id]);

  return null;
}
