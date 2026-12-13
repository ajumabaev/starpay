"use client";

import { useCallback, useMemo } from "react";

import { apiFetch } from "@/lib/api";
import type {
  GiveawayScopeFilter,
  GiveawaySortFilter,
  GiveawayStatus,
  GiveawaysListResponse,
} from "@/lib/giveaways";
import { GIVEAWAYS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";

function cacheKey(
  status: GiveawayStatus,
  scope: GiveawayScopeFilter,
  sort: GiveawaySortFilter,
): string {
  return `giveaways:list:${status}:${scope}:${sort}`;
}

export function useGiveawaysList(
  status: GiveawayStatus,
  scope: GiveawayScopeFilter,
  sort: GiveawaySortFilter,
  enabled = true,
) {
  const key = useMemo(() => cacheKey(status, scope, sort), [status, scope, sort]);
  const fetcher = useCallback(async () => {
    const params = new URLSearchParams({
      status,
      scope,
      sort,
    });
    return apiFetch<GiveawaysListResponse>(`/giveaways?${params.toString()}`);
  }, [status, scope, sort]);

  const query = useCachedQuery<GiveawaysListResponse>(key, fetcher, {
    enabled,
    staleMs: 30_000,
  });
  useDomainEventReload(GIVEAWAYS_DOMAIN_EVENTS, query.reload, {
    enabled,
    debounceMs: 0,
    invalidatePrefix: "giveaways:list:",
  });
  return query;
}