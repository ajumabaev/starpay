import { formatFiat } from "@/lib/format";
import type { Locale } from "@/lib/i18n";
import { dictionaries } from "@/lib/i18n";
import { isKnownCurrency, type AppCurrencyId } from "@/lib/i18n/locale";

const CURRENCY_LABEL_KEYS = {
  USD: "currencyUSD",
  RUB: "currencyRUB",
  UZS: "currencyUZS",
} as const satisfies Record<AppCurrencyId, string>;

const CURRENCY_SHORT_KEYS = {
  USD: "currencyUsdShort",
  RUB: "currencyRubShort",
  UZS: "currencyUzsShort",
} as const satisfies Record<AppCurrencyId, string>;

export function getCurrencyDisplayLabel(locale: Locale, id: AppCurrencyId): string {
  const key = CURRENCY_LABEL_KEYS[id];
  return dictionaries[locale][key] ?? id;
}

/** Short suffix after formatted amount (e.g. UZS / сум / so'm). */
export function getCurrencyShortLabel(locale: Locale, id: AppCurrencyId): string {
  const key = CURRENCY_SHORT_KEYS[id];
  return dictionaries[locale][key] ?? id;
}

export function appCurrencyFromString(currency: string): AppCurrencyId {
  return isKnownCurrency(currency) ? currency : "UZS";
}

export function getFiatShortLabel(locale: Locale, currency: string): string {
  return getCurrencyShortLabel(locale, appCurrencyFromString(currency));
}

export function formatFiatWithShortLabel(
  locale: Locale,
  value: string | number | null | undefined,
  currency: string | AppCurrencyId,
): string {
  const id: AppCurrencyId = isKnownCurrency(currency) ? currency : "UZS";
  return `${formatFiat(value, id)} ${getCurrencyShortLabel(locale, id)}`;
}