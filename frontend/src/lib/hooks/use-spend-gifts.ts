"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import { SPEND_GIFTS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import type { SpendGiftsResponse } from "@/lib/spend-gifts";

export function useSpendGifts(enabled = true) {
  const fetcher = useCallback(() => apiFetch<SpendGiftsResponse>("/spend-gifts"), []);
  const query = useCachedQuery<SpendGiftsResponse>("spend-gifts:list", fetcher, {
    enabled,
    staleMs: 30_000,
  });

  useDomainEventReload(SPEND_GIFTS_DOMAIN_EVENTS, query.reload, {
    enabled,
    scope: "home",
    invalidatePrefix: "spend-gifts:",
  });

  return query;
}
