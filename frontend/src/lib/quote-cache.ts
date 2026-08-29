import { peekQueryCache } from "@/lib/query-cache";
import type { BalanceTopupQuote } from "@/lib/balance";
import { quoteRates, type Quote } from "@/lib/orders";
import type { SubscriptionsMe } from "@/lib/subscriptions";

/** Display order matches BuyPremiumForm. */
export const PREMIUM_QUOTE_MONTHS = [12, 6, 3] as const;

function configVersionSuffix(configVersion?: number | null): string {
  const v = Number(configVersion);
  return Number.isFinite(v) && v > 0 ? String(Math.floor(v)) : "0";
}

export function starsQuoteCacheKey(quantity: number, configVersion?: number | null): string {
  return `orders:quote:STARS:UZS:v${configVersionSuffix(configVersion)}:${quantity}`;
}

export function premiumQuoteCacheKey(months: number, configVersion?: number | null): string {
  return `orders:quote:PREMIUM:UZS:v${configVersionSuffix(configVersion)}:${months}`;
}

export function balanceTopupQuoteCacheKey(
  quantity: number,
  configVersion?: number | null,
): string {
  return `balance:topup:quote:v${configVersionSuffix(configVersion)}:${quantity}`;
}

export function giftsListCacheKey(locale: string, userId?: number | null): string {
  return `gifts:list:${locale}:${userId != null ? String(userId) : "anon"}`;
}

/** Active plan discount from warmed subscriptions:me — badge without waiting for quote. */
export function discountFromSubscriptionsMe(): number | null {
  const me = peekQueryCache<SubscriptionsMe>("subscriptions:me");
  const pct = Number(me?.active?.plan?.discount_percent);
  return Number.isFinite(pct) && pct > 0 ? pct : null;
}

export function peekStarsQuote(quantity: number, configVersion?: number | null): Quote | undefined {
  return peekQueryCache<Quote>(starsQuoteCacheKey(quantity, configVersion));
}

export type StarsQuoteHydration = {
  liveQuote: Quote | null;
  anchorUzsPerStar: number | null;
  discountPercent: number | null;
};

export function peekStarsQuoteHydration(
  quantity: number,
  configVersion?: number | null,
): StarsQuoteHydration {
  const cached = peekStarsQuote(quantity, configVersion);
  const rates = cached ? quoteRates(cached) : null;
  const discQuote = Number(cached?.subscription_discount_percent);
  const disc =
    Number.isFinite(discQuote) && discQuote > 0
      ? discQuote
      : discountFromSubscriptionsMe();
  return {
    liveQuote: cached ?? null,
    anchorUzsPerStar: rates?.displayRate ?? null,
    discountPercent: disc,
  };
}

export type PremiumQuotesHydration = {
  priceByMonths: Partial<Record<number, string>>;
  quoteByMonths: Partial<Record<number, Quote>>;
  discountPercent: number | null;
  missingCount: number;
};

export function peekPremiumQuotesHydration(
  months: readonly number[] = PREMIUM_QUOTE_MONTHS,
  configVersion?: number | null,
): PremiumQuotesHydration {
  const priceByMonths: Partial<Record<number, string>> = {};
  const quoteByMonths: Partial<Record<number, Quote>> = {};
  let missingCount = 0;
  for (const m of months) {
    const cached = peekQueryCache<Quote>(premiumQuoteCacheKey(m, configVersion));
    if (cached) {
      priceByMonths[m] = cached.amount_fiat;
      quoteByMonths[m] = cached;
    } else {
      missingCount += 1;
    }
  }
  const sample =
    quoteByMonths[months[0] ?? 12] ||
    (Object.values(quoteByMonths)[0] as Quote | undefined);
  const discQuote = Number(sample?.subscription_discount_percent);
  const discountPercent =
    Number.isFinite(discQuote) && discQuote > 0
      ? discQuote
      : discountFromSubscriptionsMe();
  return { priceByMonths, quoteByMonths, discountPercent, missingCount };
}

export function peekBalanceTopupQuote(
  quantity: number,
  configVersion?: number | null,
): BalanceTopupQuote | undefined {
  return peekQueryCache<BalanceTopupQuote>(balanceTopupQuoteCacheKey(quantity, configVersion));
}

export type BalanceTopupQuoteHydration = {
  quote: BalanceTopupQuote | null;
  anchorUzsPerStar: number | null;
};

export function peekBalanceTopupQuoteHydration(
  quantity: number,
  configVersion?: number | null,
): BalanceTopupQuoteHydration {
  const cached = peekBalanceTopupQuote(quantity, configVersion);
  const qty = Number(cached?.quantity ?? quantity);
  const fiat = Number(cached?.amount_fiat);
  const anchorUzsPerStar =
    Number.isFinite(qty) && qty > 0 && Number.isFinite(fiat) && fiat > 0 ? fiat / qty : null;
  return { quote: cached ?? null, anchorUzsPerStar };
}
