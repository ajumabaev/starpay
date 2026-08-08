import { apiFetch } from "@/lib/api";
import {
  detectPreferredCurrency,
  readStoredCurrency,
  writeStoredCurrency,
} from "@/lib/currency-preference";
import { isKnownCurrency } from "@/lib/i18n/locale";

/** One-shot sync: localStorage → PATCH, or persist server value / detect once. */
export async function syncPreferredCurrencyOnLogin(user: {
  preferred_currency?: string;
  locale?: string;
  timezone?: string;
}): Promise<string | null> {
  const stored = readStoredCurrency();
  if (stored) {
    if (stored !== user.preferred_currency) {
      await apiFetch("/me", {
        method: "PATCH",
        body: JSON.stringify({ preferred_currency: stored }),
      });
      return stored;
    }
    return null;
  }

  if (isKnownCurrency(user.preferred_currency)) {
    writeStoredCurrency(user.preferred_currency);
    return null;
  }

  const detected = detectPreferredCurrency(user.timezone);
  writeStoredCurrency(detected);
  await apiFetch("/me", {
    method: "PATCH",
    body: JSON.stringify({ preferred_currency: detected }),
  });
  return detected;
}
