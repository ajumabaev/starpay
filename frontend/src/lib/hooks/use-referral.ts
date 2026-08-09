"use client";

import { useCallback } from "react";

import { apiFetch } from "@/lib/api";
import { ORDER_STATUS_CHANGED, REWARDS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { useInfinitePagedQuery } from "@/lib/hooks/use-infinite-paged-query";
import type { ReferralInvitee, ReferralInviteesPage, ReferralSummary } from "@/lib/rewards";

const REFERRAL_DOMAIN_EVENTS = [...REWARDS_DOMAIN_EVENTS, ORDER_STATUS_CHANGED] as const;

export function useReferralSummary(enabled = true) {
  const fetcher = useCallback(() => apiFetch<ReferralSummary>("/referral"), []);
  const query = useCachedQuery<ReferralSummary>("referral:summary", fetcher, {
    enabled,
    staleMs: 90_000,
  });
  useDomainEventReload(REFERRAL_DOMAIN_EVENTS, query.reload, {
    enabled,
    invalidatePrefix: "referral:",
  });
  return query;
}

/** @deprecated Prefer useReferralInviteesInfinite for list UIs. */
export function useReferralInvitees(enabled = true) {
  const fetcher = useCallback(
    () => apiFetch<ReferralInviteesPage>("/referral/invitees?page=1&page_size=50"),
    [],
  );
  return useCachedQuery<ReferralInviteesPage>("referral:invitees", fetcher, {
    enabled,
    staleMs: 90_000,
  });
}

export function useReferralInviteesInfinite(enabled = true) {
  const fetchPage = useCallback(async (page: number, pageSize: number) => {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    const data = await apiFetch<ReferralInviteesPage>(`/referral/invitees?${params.toString()}`);
    return { items: data.items, total: data.total };
  }, []);

  const query = useInfinitePagedQuery<ReferralInvitee>({
    key: enabled ? "referral:invitees:infinite" : null,
    enabled,
    pageSize: 5,
    staleMs: 90_000,
    fetchPage,
    getItemId: (row) =>
      `${row.display_name}-${row.completed_orders}-${row.earned_stars}`,
  });

  useDomainEventReload(REFERRAL_DOMAIN_EVENTS, query.reload, {
    enabled,
    invalidatePrefix: "referral:",
  });

  return query;
}
