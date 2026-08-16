import { apiFetch } from "@/lib/api";
import {
  clientTimezone,
  detectPreferredCurrency,
  isPlaceholderTimezone,
  readStoredCurrency,
  writeStoredCurrency,
} from "@/lib/currency-preference";
import { isKnownCurrency } from "@/lib/i18n/locale";

/**
 * One-shot after login.
 *
 * Bot /start has no timezone (Telegram does not send it) so the user is UTC+USD.
 * The Mini App knows the device IANA zone — upgrade only that auto-default.
 * A real timezone already on the user, or a non-USD currency, is left alone.
 */
export async function syncPreferredCurrencyOnLogin(user: {
  preferred_currency?: string;
  locale?: string;
  timezone?: string;
}): Promise<string | null> {
  const deviceTz = clientTimezone();
  const effectiveTz = !isPlaceholderTimezone(user.timezone)
    ? (user.timezone || "").trim()
    : deviceTz || "";
  const detected = detectPreferredCurrency(effectiveTz);
  const serverStillUtcDefault =
    isPlaceholderTimezone(user.timezone) &&
    (user.preferred_currency || "USD").toUpperCase() === "USD";

  if (serverStillUtcDefault && detected !== "USD" && effectiveTz) {
    writeStoredCurrency(detected);
    await apiFetch("/me", {
      method: "PATCH",
      body: JSON.stringify({
        preferred_currency: detected,
        timezone: effectiveTz,
      }),
    });
    return detected;
  }

  const stored = readStoredCurrency();
  if (stored) {
    const storedLooksStaleDefault =
      stored === "USD" &&
      isKnownCurrency(user.preferred_currency) &&
      user.preferred_currency !== "USD" &&
      !isPlaceholderTimezone(user.timezone);
    if (storedLooksStaleDefault) {
      writeStoredCurrency(user.preferred_currency);
      return null;
    }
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

  writeStoredCurrency(detected);
  await apiFetch("/me", {
    method: "PATCH",
    body: JSON.stringify({
      preferred_currency: detected,
      ...(effectiveTz ? { timezone: effectiveTz } : {}),
    }),
  });
  return detected;
}
