"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import { GIVEAWAY_TICKETS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";

export type GiveawayTicketsSnapshot = {
  available: number;
  lifetime_earned: number;
  spend_remainder_uzs: string;
  threshold_uzs: string;
  enabled: boolean;
};

export function useGiveawayTickets(enabled = true) {
  const fetcher = useCallback(
    () => apiFetch<GiveawayTicketsSnapshot>("/giveaway/tickets"),
    [],
  );
  const query = useCachedQuery<GiveawayTicketsSnapshot>("giveaway-tickets:balance", fetcher, {
    enabled,
    staleMs: 45_000,
  });

  useDomainEventReload(GIVEAWAY_TICKETS_DOMAIN_EVENTS, query.reload, {
    enabled,
    invalidatePrefix: "giveaway-tickets:",
  });

  return query;
}
