"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { resolveEffectiveTheme } from "@/lib/app-theme";
import { apiFetch } from "@/lib/api";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { peekQueryCache } from "@/lib/query-cache";
import {
  mergeShopAnnouncementItems,
  parseShopAnnouncementItems,
  shopAnnouncementDisplayUrl,
  warmShopAnnouncementImages,
  type ShopAnnouncementItem,
  type ShopAnnouncementsPagedResponse,
} from "@/lib/shop-announcements";
import {
  resolveThemePreference,
  subscribeThemePreference,
} from "@/lib/theme-preference-store";

export const SHOP_ANNOUNCEMENTS_PAGE_SIZE = 3;

export function shopAnnouncementsCacheKey(locale: string, appearance: string): string {
  return `shop-announcements:public:v6:${locale}:${appearance}`;
}

export function shopAnnouncementsFetchPath(
  locale: string,
  appearance: string,
  page = 1,
  pageSize = SHOP_ANNOUNCEMENTS_PAGE_SIZE,
): string {
  const q = new URLSearchParams({
    locale,
    appearance,
    page: String(page),
    page_size: String(pageSize),
  });
  return `/public/shop-announcements?${q}`;
}

export type ShopAnnouncementSlide = ShopAnnouncementItem & {
  display_image_url: string;
  display_image_srcset?: string;
  display_image_fallback?: string;
};

type UseShopAnnouncementsOptions = {
  /** Fetch only when the banner is in view (shop home). */
  enabled?: boolean;
};

export function useShopAnnouncements(options: UseShopAnnouncementsOptions = {}) {
  const enabled = options.enabled ?? true;
  const { locale, user } = useAuth();
  const themeMode = useSyncExternalStore(
    subscribeThemePreference,
    () => resolveThemePreference(user?.theme_mode),
    () => "system" as const,
  );
  const appearance = resolveEffectiveTheme(themeMode);
  const cacheKey = shopAnnouncementsCacheKey(locale, appearance);

  const fetcher = useCallback(
    () =>
      apiFetch<ShopAnnouncementsPagedResponse>(
        shopAnnouncementsFetchPath(locale, appearance, 1, SHOP_ANNOUNCEMENTS_PAGE_SIZE),
      ),
    [appearance, locale],
  );

  const query = useCachedQuery<ShopAnnouncementsPagedResponse>(cacheKey, fetcher, {
    staleMs: 60_000,
    enabled,
  });

  const [extraItems, setExtraItems] = useState<ShopAnnouncementItem[]>([]);
  const [nextPage, setNextPage] = useState(2);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const loadingMoreRef = useRef(false);

  const firstPage =
    query.data ?? peekQueryCache<ShopAnnouncementsPagedResponse>(cacheKey);

  useEffect(() => {
    setExtraItems([]);
    setNextPage(2);
    loadingMoreRef.current = false;
    setLoadingMore(false);
  }, [cacheKey]);

  useEffect(() => {
    if (!firstPage) return;
    setHasMore(Boolean(firstPage.has_more));
  }, [firstPage]);

  const items = useMemo(() => {
    const pageItems = parseShopAnnouncementItems(firstPage?.items);
    return mergeShopAnnouncementItems(pageItems, extraItems);
  }, [extraItems, firstPage?.items]);

  const slides = useMemo((): ShopAnnouncementSlide[] => {
    return items.map((item) => ({
      ...item,
      display_image_url: item.image_url,
      display_image_srcset: item.image_srcset,
      display_image_fallback: shopAnnouncementDisplayUrl(item),
    }));
  }, [items]);

  useEffect(() => {
    if (!items.length) return;
    warmShopAnnouncementImages(items);
  }, [items]);

  const loadMore = useCallback(async () => {
    if (!enabled || !hasMore || loadingMoreRef.current) return;
    loadingMoreRef.current = true;
    setLoadingMore(true);
    try {
      const res = await apiFetch<ShopAnnouncementsPagedResponse>(
        shopAnnouncementsFetchPath(locale, appearance, nextPage, SHOP_ANNOUNCEMENTS_PAGE_SIZE),
      );
      const chunk = parseShopAnnouncementItems(res.items);
      if (chunk.length) {
        setExtraItems((prev) => mergeShopAnnouncementItems(prev, chunk));
      }
      setNextPage((p) => p + 1);
      setHasMore(Boolean(res.has_more));
    } catch {
      /* keep carousel usable on partial data */
    } finally {
      loadingMoreRef.current = false;
      setLoadingMore(false);
    }
  }, [appearance, enabled, hasMore, locale, nextPage]);

  return {
    ...query,
    data: firstPage,
    slides,
    items,
    visible: slides.length > 0,
    appearance,
    hasMore,
    loadMore,
    loadingMore,
  };
}