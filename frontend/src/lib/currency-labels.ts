import type { Locale } from "@/lib/i18n";
import { dictionaries } from "@/lib/i18n";
import type { AppCurrencyId } from "@/lib/i18n/locale";

const CURRENCY_LABEL_KEYS = {
  USD: "currencyUSD",
  RUB: "currencyRUB",
  UZS: "currencyUZS",
} as const satisfies Record<AppCurrencyId, string>;

export function getCurrencyDisplayLabel(locale: Locale, id: AppCurrencyId): string {
  const key = CURRENCY_LABEL_KEYS[id];
  return dictionaries[locale][key] ?? id;
}
