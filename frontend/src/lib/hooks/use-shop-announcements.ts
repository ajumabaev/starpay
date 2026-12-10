"use client";

import { useCallback, useEffect, useMemo } from "react";

import { apiFetch } from "@/lib/api";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { peekQueryCache } from "@/lib/query-cache";
import {
  parseShopAnnouncementItems,
  type ShopAnnouncementsResponse,
} from "@/lib/shop-announcements";
import { warmImageUrls } from "@/lib/warm-media";

const SHOP_ANNOUNCEMENTS_CACHE_KEY = "shop-announcements:public:v2";

export function useShopAnnouncements() {
  const fetcher = useCallback(
    () => apiFetch<ShopAnnouncementsResponse>("/public/shop-announcements"),
    [],
  );
  const query = useCachedQuery<ShopAnnouncementsResponse>(SHOP_ANNOUNCEMENTS_CACHE_KEY, fetcher, {
    staleMs: 60_000,
  });

  const data = useMemo(
    () => query.data ?? peekQueryCache<ShopAnnouncementsResponse>(SHOP_ANNOUNCEMENTS_CACHE_KEY),
    [query.data],
  );

  const slides = useMemo(() => parseShopAnnouncementItems(data), [data]);

  useEffect(() => {
    if (!slides.length) return;
    warmImageUrls(
      slides.map((s) => s.image_url),
      slides.length,
    );
  }, [slides]);

  return { ...query, data, slides, visible: slides.length > 0 };
}