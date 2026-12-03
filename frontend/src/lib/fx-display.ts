import { getCurrencyShortLabel } from "@/lib/currency-labels";
import { formatFiat } from "@/lib/format";
import type { Locale } from "@/lib/i18n";
import type { AppCurrencyId } from "@/lib/i18n/locale";

export type FxDisplayRates = {
  usd_uzs_rate?: string | number | null;
  usd_rub_rate?: string | number | null;
};

/** Convert an amount denominated in UZS into the display currency. */
export function convertUzsToDisplay(
  amountUzs: string | number | null | undefined,
  currency: AppCurrencyId,
  rates: FxDisplayRates | null | undefined,
): number {
  const uzs = Number(amountUzs ?? 0);
  if (!Number.isFinite(uzs)) return 0;
  if (currency === "UZS") return uzs;

  const usdUzs = Number(rates?.usd_uzs_rate);
  if (!Number.isFinite(usdUzs) || usdUzs <= 0) return uzs;

  const usd = uzs / usdUzs;
  if (currency === "USD") return usd;

  const usdRub = Number(rates?.usd_rub_rate);
  if (!Number.isFinite(usdRub) || usdRub <= 0) return usd;
  return usd * usdRub;
}

/** Format UZS amount in the user's preferred display currency. */
export function formatUzsAsDisplay(
  amountUzs: string | number | null | undefined,
  currency: AppCurrencyId,
  rates: FxDisplayRates | null | undefined,
  locale: Locale,
): string {
  const converted = convertUzsToDisplay(amountUzs, currency, rates);
  return `${formatFiat(converted, currency)} ${getCurrencyShortLabel(locale, currency)}`;
}

/** Convert a USD amount into the display currency. */
export function convertUsdToDisplay(
  amountUsd: string | number | null | undefined,
  currency: AppCurrencyId,
  rates: FxDisplayRates | null | undefined,
): number {
  const usd = Number(amountUsd ?? 0);
  if (!Number.isFinite(usd)) return 0;
  if (currency === "USD") return usd;

  const usdUzs = Number(rates?.usd_uzs_rate);
  if (currency === "UZS") {
    if (!Number.isFinite(usdUzs) || usdUzs <= 0) return usd;
    return usd * usdUzs;
  }

  const usdRub = Number(rates?.usd_rub_rate);
  if (currency === "RUB") {
    if (!Number.isFinite(usdRub) || usdRub <= 0) return usd;
    return usd * usdRub;
  }
  return usd;
}

/** Format USD amount in the user's preferred display currency. */
export function formatUsdAsDisplay(
  amountUsd: string | number | null | undefined,
  currency: AppCurrencyId,
  rates: FxDisplayRates | null | undefined,
  locale: Locale,
): string {
  const converted = convertUsdToDisplay(amountUsd, currency, rates);
  return `${formatFiat(converted, currency)} ${getCurrencyShortLabel(locale, currency)}`;
}

/** Format spend-gift threshold: prefer exact UZS when user displays UZS (admin entry). */
export function formatSpendThresholdAsDisplay(
  thresholdUsd: string | number | null | undefined,
  thresholdUzs: string | number | null | undefined,
  currency: AppCurrencyId,
  rates: FxDisplayRates | null | undefined,
  locale: Locale,
): string {
  if (currency === "UZS") {
    const uzs = Number(thresholdUzs ?? 0);
    if (Number.isFinite(uzs) && uzs > 0) {
      return `${formatFiat(uzs, "UZS")} ${getCurrencyShortLabel(locale, "UZS")}`;
    }
  }
  return formatUsdAsDisplay(thresholdUsd, currency, rates, locale);
}