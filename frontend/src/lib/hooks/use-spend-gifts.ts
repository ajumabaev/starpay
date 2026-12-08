"use client";

import { useCallback, useEffect, useMemo } from "react";

import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { SPEND_GIFTS_DOMAIN_EVENTS } from "@/lib/domain-sync";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { useDomainEventReload } from "@/lib/hooks/use-domain-event-reload";
import { peekQueryCache } from "@/lib/query-cache";
import type { SpendGiftsResponse } from "@/lib/spend-gifts";
import { warmImageUrls } from "@/lib/warm-media";

const SPEND_GIFTS_CACHE_KEY = "spend-gifts:list";

export function useSpendGifts() {
  const { user, publicConfig } = useAuth();
  const featureOn = Boolean(publicConfig?.spend_gifts_enabled);
  const visible = Boolean(user) && featureOn;
  // Fetch while config is still loading so /shop remounts hit cache like referral.
  const fetchEnabled =
    Boolean(user) &&
    (featureOn || publicConfig == null || publicConfig.spend_gifts_enabled === undefined);

  const fetcher = useCallback(() => apiFetch<SpendGiftsResponse>("/spend-gifts"), []);
  const query = useCachedQuery<SpendGiftsResponse>(SPEND_GIFTS_CACHE_KEY, fetcher, {
    enabled: fetchEnabled,
    staleMs: 30_000,
  });

  useDomainEventReload(SPEND_GIFTS_DOMAIN_EVENTS, query.reload, {
    enabled: fetchEnabled,
    scope: "home",
    invalidatePrefix: "spend-gifts:",
  });

  const data = useMemo(
    () => query.data ?? (fetchEnabled ? peekQueryCache<SpendGiftsResponse>(SPEND_GIFTS_CACHE_KEY) : undefined),
    [fetchEnabled, query.data],
  );

  const loading =
    query.loading && data === undefined && peekQueryCache<SpendGiftsResponse>(SPEND_GIFTS_CACHE_KEY) === undefined;

  useEffect(() => {
    const rows = data?.items;
    if (!rows?.length) return;
    warmImageUrls(
      rows.map((item) => item.gift?.thumb_url || item.gift?.preview_url),
      rows.length,
    );
  }, [data?.items]);

  return { ...query, data, loading, visible };
}
