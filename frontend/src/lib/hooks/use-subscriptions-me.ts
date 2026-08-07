"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import { SUBSCRIPTIONS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import type { SubscriptionsMe } from "@/lib/subscriptions";

export function useSubscriptionsMe(enabled = true) {
  const fetcher = useCallback(() => apiFetch<SubscriptionsMe>("/subscriptions/me"), []);
  const query = useCachedQuery<SubscriptionsMe>("subscriptions:me", fetcher, {
    enabled,
    staleMs: 45_000,
  });

  useDomainEventReload(SUBSCRIPTIONS_DOMAIN_EVENTS, query.reload, {
    enabled,
    invalidatePrefix: "subscriptions:",
  });

  return query;
}
