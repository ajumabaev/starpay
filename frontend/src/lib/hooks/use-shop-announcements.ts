"use client";

import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { resolveEffectiveTheme } from "@/lib/app-theme";
import { apiFetch } from "@/lib/api";
import { useCachedQuery } from "@/lib/hooks/use-cached-query";
import { peekQueryCache } from "@/lib/query-cache";
import {
  parseShopAnnouncementItems,
  pickShopAnnouncementImage,
  warmShopAnnouncementImages,
  type ShopAnnouncementItem,
  type ShopAnnouncementsResponse,
} from "@/lib/shop-announcements";
import {
  resolveThemePreference,
  subscribeThemePreference,
} from "@/lib/theme-preference-store";

export function shopAnnouncementsCacheKey(locale: string): string {
  return `shop-announcements:public:v4:${locale}`;
}

export type ShopAnnouncementSlide = ShopAnnouncementItem & {
  display_image_url: string;
};

export function useShopAnnouncements() {
  const { locale, user } = useAuth();
  const cacheKey = shopAnnouncementsCacheKey(locale);

  const themeMode = useSyncExternalStore(
    subscribeThemePreference,
    () => resolveThemePreference(user?.theme_mode),
    () => "system" as const,
  );
  const appearance = resolveEffectiveTheme(themeMode);

  const fetcher = useCallback(
    () => apiFetch<ShopAnnouncementsResponse>("/public/shop-announcements"),
    [],
  );
  const query = useCachedQuery<ShopAnnouncementsResponse>(cacheKey, fetcher, {
    staleMs: 60_000,
  });

  const data = useMemo(
    () => query.data ?? peekQueryCache<ShopAnnouncementsResponse>(cacheKey),
    [cacheKey, query.data],
  );

  const slides = useMemo((): ShopAnnouncementSlide[] => {
    return parseShopAnnouncementItems(data).map((item) => ({
      ...item,
      display_image_url: pickShopAnnouncementImage(item, appearance),
    }));
  }, [appearance, data]);

  useEffect(() => {
    warmShopAnnouncementImages(parseShopAnnouncementItems(data), appearance);
  }, [appearance, data]);

  return { ...query, data, slides, visible: slides.length > 0, appearance };
}