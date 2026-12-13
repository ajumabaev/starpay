"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import type { GiveawayDetail } from "@/lib/giveaways";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { GIVEAWAYS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";

export function useGiveawayDetail(id: string, enabled = true) {
  const key = `giveaways:detail:${id}`;
  const fetcher = useCallback(() => apiFetch<GiveawayDetail>(`/giveaways/${encodeURIComponent(id)}`), [id]);
  const query = useCachedQuery<GiveawayDetail>(key, fetcher, {
    enabled: enabled && Boolean(id),
    staleMs: 30_000,
  });
  useDomainEventReload(GIVEAWAYS_DOMAIN_EVENTS, query.reload, {
    enabled: enabled && Boolean(id),
    debounceMs: 0,
    invalidatePrefix: `giveaways:detail:${id}`,
  });
  return query;
}