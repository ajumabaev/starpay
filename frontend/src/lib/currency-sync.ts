import { apiFetch } from "@/lib/api";
import {
  clientTimezone,
  detectPreferredCurrency,
  isPlaceholderTimezone,
  writeStoredCurrency,
} from "@/lib/currency-preference";
import { isKnownCurrency } from "@/lib/i18n/locale";

/**
 * One-shot after login.
 *
 * Bot /start has no timezone (Telegram does not send it) → user is UTC + USD.
 * Mini App knows the device IANA zone — upgrade that auto-default once.
 *
 * Once the user has a real timezone or a non-default currency, preferred_currency
 * is sticky (DB wins). localStorage never overwrites the server.
 */
export async function syncPreferredCurrencyOnLogin(user: {
  preferred_currency?: string;
  locale?: string;
  timezone?: string;
}): Promise<string | null> {
  const deviceTz = clientTimezone();
  const serverCurrency = (user.preferred_currency || "USD").toUpperCase();
  const serverStillUtcDefault =
    isPlaceholderTimezone(user.timezone) && serverCurrency === "USD";

  // First Mini App open after bot create: attach device TZ + detect currency.
  if (serverStillUtcDefault && deviceTz && !isPlaceholderTimezone(deviceTz)) {
    const detected = detectPreferredCurrency(deviceTz);
    writeStoredCurrency(detected);
    await apiFetch("/me", {
      method: "PATCH",
      body: JSON.stringify({
        preferred_currency: detected,
        timezone: deviceTz,
      }),
    });
    return detected !== serverCurrency ? detected : null;
  }

  // Sticky preference — mirror DB → localStorage only (never the reverse).
  if (isKnownCurrency(user.preferred_currency)) {
    writeStoredCurrency(user.preferred_currency);
    // Still fill timezone if bot left UTC but currency was already chosen.
    if (isPlaceholderTimezone(user.timezone) && deviceTz && !isPlaceholderTimezone(deviceTz)) {
      await apiFetch("/me", {
        method: "PATCH",
        body: JSON.stringify({ timezone: deviceTz }),
      });
    }
    return null;
  }

  // No currency on user (unexpected) — detect once from best available TZ.
  const effectiveTz = !isPlaceholderTimezone(user.timezone)
    ? (user.timezone || "").trim()
    : deviceTz || "";
  const detected = detectPreferredCurrency(effectiveTz);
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
