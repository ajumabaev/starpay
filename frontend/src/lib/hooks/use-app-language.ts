"use client";

import { useCallback, useRef } from "react";

import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { dictionaries } from "@/lib/i18n";
import { getLanguageLabel, type AppLanguageId } from "@/lib/i18n/locale";
import { getCurrentLocale } from "@/lib/locale-preference";
import { showToast } from "@/lib/toast-store";
import { prefetchShopAnnouncements } from "@/lib/warm-app-data";

export function useAppLanguage() {
  const { locale, setLocale, user, refreshMe } = useAuth();
  const requestIdRef = useRef(0);

  const setLanguage = useCallback(
    async (nextId: AppLanguageId) => {
      if (nextId === locale) return;

      const requestId = ++requestIdRef.current;
      setLocale(nextId);
      prefetchShopAnnouncements(nextId);

      if (!user) return;

      try {
        await apiFetch("/me", { method: "PATCH", body: JSON.stringify({ locale: nextId }) });
        if (requestId !== requestIdRef.current) return;
        await refreshMe();
        showToast(dictionaries[nextId].languageUpdated, "success", 2200, "prefs:language");
      } catch (error) {
        if (requestId !== requestIdRef.current) return;
        showApiErrorToast(error, getCurrentLocale());
      }
    },
    [locale, refreshMe, setLocale, user],
  );

  return {
    languageId: locale,
    languageLabel: getLanguageLabel(locale),
    setLanguage,
  };
}
