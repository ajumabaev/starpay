"use client";

import { useCallback, useRef, useSyncExternalStore } from "react";

import { useAuth } from "@/components/auth-provider";
import { applyDocumentTheme, type AppThemeMode } from "@/lib/app-theme";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { dictionaries } from "@/lib/i18n";
import { getCurrentLocale } from "@/lib/locale-preference";
import { getThemeLabel } from "@/lib/theme-labels";
import {
  adoptThemePreference,
  clearOptimisticThemePreference,
  resolveThemePreference,
  setOptimisticThemePreference,
  subscribeThemePreference,
} from "@/lib/theme-preference-store";
import { showToast } from "@/lib/toast-store";
import { syncTelegramThemeChromeForPreference } from "@/lib/telegram-theme-chrome";
import { prefetchShopAnnouncements } from "@/lib/warm-app-data";

export function useAppTheme() {
  const { locale, user, refreshMe } = useAuth();
  const requestIdRef = useRef(0);

  useSyncExternalStore(
    subscribeThemePreference,
    () => resolveThemePreference(user?.theme_mode),
    () => "system" as AppThemeMode,
  );

  const themeId = resolveThemePreference(user?.theme_mode);

  const setTheme = useCallback(
    async (nextId: AppThemeMode) => {
      if (nextId === themeId) return;

      const requestId = ++requestIdRef.current;
      setOptimisticThemePreference(nextId);
      syncTelegramThemeChromeForPreference(nextId);
      applyDocumentTheme(nextId);
      prefetchShopAnnouncements();

      if (!user) return;

      try {
        await apiFetch("/me", { method: "PATCH", body: JSON.stringify({ theme_mode: nextId }) });
        if (requestId !== requestIdRef.current) return;
        await refreshMe();
        clearOptimisticThemePreference();
        showToast(dictionaries[locale].themeUpdated, "success", 2200, "prefs:theme");
      } catch (error) {
        if (requestId !== requestIdRef.current) return;
        clearOptimisticThemePreference();
        const restored = adoptThemePreference(user?.theme_mode);
        applyDocumentTheme(restored);
        syncTelegramThemeChromeForPreference(restored);
        showApiErrorToast(error, getCurrentLocale());
      }
    },
    [locale, refreshMe, themeId, user],
  );

  return {
    themeId,
    themeLabel: getThemeLabel(themeId, locale),
    setTheme,
  };
}