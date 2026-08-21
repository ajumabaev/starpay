import { peekQueryCache } from "@/lib/query-cache";
import { quoteRates, type Quote } from "@/lib/orders";
import type { SubscriptionsMe } from "@/lib/subscriptions";

/** Display order matches BuyPremiumForm. */
export const PREMIUM_QUOTE_MONTHS = [12, 6, 3] as const;

export function starsQuoteCacheKey(quantity: number): string {
  return `orders:quote:STARS:UZS:${quantity}`;
}

export function premiumQuoteCacheKey(months: number): string {
  return `orders:quote:PREMIUM:UZS:${months}`;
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

export function peekStarsQuote(quantity: number): Quote | undefined {
  return peekQueryCache<Quote>(starsQuoteCacheKey(quantity));
}

export type StarsQuoteHydration = {
  liveQuote: Quote | null;
  anchorUzsPerStar: number | null;
  discountPercent: number | null;
};

export function peekStarsQuoteHydration(quantity: number): StarsQuoteHydration {
  const cached = peekStarsQuote(quantity);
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
): PremiumQuotesHydration {
  const priceByMonths: Partial<Record<number, string>> = {};
  const quoteByMonths: Partial<Record<number, Quote>> = {};
  let missingCount = 0;
  for (const m of months) {
    const cached = peekQueryCache<Quote>(premiumQuoteCacheKey(m));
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
