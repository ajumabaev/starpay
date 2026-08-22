"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { showApiErrorToast } from "@/lib/api-errors";
import { readStoredCurrency, writeStoredCurrency } from "@/lib/currency-preference";
import { dictionaries } from "@/lib/i18n";
import { isKnownCurrency, type AppCurrencyId } from "@/lib/i18n/locale";
import { getCurrentLocale } from "@/lib/locale-preference";
import { showToast } from "@/lib/toast-store";

function resolveCurrencyId(
  userCurrency: string | undefined,
  optimistic: AppCurrencyId | null,
): AppCurrencyId {
  if (optimistic) return optimistic;
  // DB /me wins over localStorage (same sticky rule as locale).
  if (isKnownCurrency(userCurrency)) return userCurrency;
  const stored = readStoredCurrency();
  if (stored) return stored;
  return "USD";
}

export function useAppCurrency() {
  const { user, refreshMe } = useAuth();
  const [optimistic, setOptimistic] = useState<AppCurrencyId | null>(null);
  const requestIdRef = useRef(0);

  const currencyId = resolveCurrencyId(user?.preferred_currency, optimistic);

  // Drop optimistic once server catches up.
  useEffect(() => {
    if (!optimistic) return;
    if (isKnownCurrency(user?.preferred_currency) && user.preferred_currency === optimistic) {
      setOptimistic(null);
    }
  }, [optimistic, user?.preferred_currency]);

  const setCurrency = useCallback(
    async (nextId: AppCurrencyId) => {
      if (nextId === currencyId) return;

      const requestId = ++requestIdRef.current;
      setOptimistic(nextId);
      writeStoredCurrency(nextId);

      if (!user) return;

      try {
        await apiFetch("/me", { method: "PATCH", body: JSON.stringify({ preferred_currency: nextId }) });
        if (requestId !== requestIdRef.current) return;
        await refreshMe();
        showToast(dictionaries[getCurrentLocale()].currencyUpdated, "success", 2200, "prefs:currency");
      } catch (error) {
        if (requestId !== requestIdRef.current) return;
        setOptimistic(null);
        showApiErrorToast(error, getCurrentLocale());
      }
    },
    [currencyId, refreshMe, user],
  );

  return { currencyId, setCurrency };
}
