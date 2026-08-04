"use client";

import { useCallback, useRef } from "react";

import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { dictionaries } from "@/lib/i18n";
import type { AppCurrencyId } from "@/lib/i18n/locale";
import { getCurrentLocale } from "@/lib/locale-preference";
import { showToast } from "@/lib/toast-store";

export function useAppCurrency() {
  const { user, refreshMe } = useAuth();
  const currencyId = (user?.preferred_currency || "UZS") as AppCurrencyId;
  const requestIdRef = useRef(0);

  const setCurrency = useCallback(
    async (nextId: AppCurrencyId) => {
      if (nextId === currencyId) return;

      const requestId = ++requestIdRef.current;

      try {
        await apiFetch("/me", { method: "PATCH", body: JSON.stringify({ preferred_currency: nextId }) });
        if (requestId !== requestIdRef.current) return;
        await refreshMe();
        showToast(dictionaries[getCurrentLocale()].currencyUpdated, "success", 2200, "prefs:currency");
      } catch (error) {
        if (requestId !== requestIdRef.current) return;
        showApiErrorToast(error, getCurrentLocale());
      }
    },
    [currencyId, refreshMe],
  );

  return { currencyId, setCurrency };
}
