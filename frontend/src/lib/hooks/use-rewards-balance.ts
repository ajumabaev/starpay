"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import { REWARDS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import type { RewardsBalance } from "@/lib/rewards";

export function useRewardsBalance(enabled = true) {
  const fetcher = useCallback(() => apiFetch<RewardsBalance>("/rewards"), []);
  const query = useCachedQuery<RewardsBalance>("rewards:balance", fetcher, {
    enabled,
    staleMs: 45_000,
  });

  // The header stays mounted forever, so cache invalidation alone would never
  // repaint it — reward events must refetch the live consumer.
  useDomainEventReload(REWARDS_DOMAIN_EVENTS, query.reload, {
    enabled,
    invalidatePrefix: "rewards:",
  });

  return query;
}
