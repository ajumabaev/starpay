import { apiFetch } from "@/lib/api";
import { applyStackedDiscounts, formatDiscountBadge, resolveVolumeDiscountPercent } from "@/lib/orders";
import type { VolumeDiscountTier } from "@/lib/orders";
import { fetchQueryCache, isQueryCacheFresh, peekQueryCache, writeQueryCache } from "@/lib/query-cache";

export type LandingStarsPriceRow = {
  quantity: number;
  amount_fiat: string;
  amount_fiat_before_discount?: string | null;
  volume_discount_percent?: string;
};

export type LandingStarsPricingPayload = {
  items: LandingStarsPriceRow[];
  /** Retail UZS per one Star (before volume discount). */
  uzs_per_star?: string;
  /** Same tiers as /public/config — for badges when config fetch races pricing. */
  volume_discounts?: VolumeDiscountTier;
  min_quantity?: number;
  max_quantity?: number;
};

export type LandingStarsQuoteRow = LandingStarsPriceRow & {
  volume_discounts?: VolumeDiscountTier;
};

const LANDING_QUOTE_STALE_MS = 60_000;

export function landingStarsQuoteCacheKey(
  quantity: number,
  configVersion?: number | null,
): string {
  const v = Number(configVersion);
  const ver = Number.isFinite(v) && v > 0 ? String(Math.floor(v)) : "0";
  return `landing:stars-quote:v${ver}:${quantity}`;
}

export async function fetchLandingStarsQuoteCached(
  quantity: number,
  configVersion?: number | null,
): Promise<LandingStarsQuoteRow> {
  const key = landingStarsQuoteCacheKey(quantity, configVersion);
  return fetchQueryCache<LandingStarsQuoteRow>(key, () =>
    apiFetch<LandingStarsQuoteRow>(`/public/stars-quote?quantity=${quantity}`, {
      skipAuthRefresh: true,
    }),
  );
}

export function peekLandingStarsQuote(
  quantity: number,
  configVersion?: number | null,
): LandingStarsQuoteRow | undefined {
  return peekQueryCache<LandingStarsQuoteRow>(landingStarsQuoteCacheKey(quantity, configVersion));
}

export function isLandingStarsQuoteFresh(
  quantity: number,
  configVersion?: number | null,
): boolean {
  return isQueryCacheFresh(landingStarsQuoteCacheKey(quantity, configVersion), LANDING_QUOTE_STALE_MS);
}

export function seedLandingStarsQuoteCache(
  rows: LandingStarsPriceRow[],
  configVersion?: number | null,
): void {
  for (const row of rows) {
    if (row.quantity > 0) {
      writeQueryCache(landingStarsQuoteCacheKey(row.quantity, configVersion), row);
    }
  }
}

const LANDING_STAR_QUANTITIES = [500, 1000, 2500, 5000] as const;

const LANDING_STARS_CARD_COUNT = 4;
const SESSION_KEY = "landing:stars-pricing";

export function peekLandingStarsPricing(): LandingStarsPricingPayload | undefined {
  if (typeof sessionStorage === "undefined") return undefined;
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as LandingStarsPricingPayload;
    if (!parsed?.items?.length) return undefined;
    return parsed;
  } catch {
    return undefined;
  }
}

/** Four ascending package qtys from API (random sample on backend, stable per tab session). */
export function landingStarsTierQuantities(items: LandingStarsPriceRow[]): number[] {
  const fromApi = items
    .map((r) => r.quantity)
    .filter((q) => q > 0)
    .sort((a, b) => a - b)
    .slice(0, LANDING_STARS_CARD_COUNT);
  if (fromApi.length) return fromApi;
  return [...LANDING_STAR_QUANTITIES];
}

export function retailUzsPerStarFromPricing(
  items: LandingStarsPriceRow[],
  uzsPerStarHint?: string | null,
): number | null {
  const hinted = Number(uzsPerStarHint);
  if (Number.isFinite(hinted) && hinted > 0) return hinted;

  const first = items[0];
  if (!first) return null;
  const qty = first.quantity;
  if (qty <= 0) return null;
  const before = Number(first.amount_fiat_before_discount ?? first.amount_fiat);
  if (!Number.isFinite(before) || before <= 0) return null;
  return before / qty;
}

/** Volume badge — same source as BuyStarsForm package rows (config tiers, not quote field). */
export function landingStarsVolumeBadge(
  qty: number,
  volumeTiers: VolumeDiscountTier | undefined,
): string {
  return formatDiscountBadge(resolveVolumeDiscountPercent(volumeTiers, qty));
}

export function landingTierFiatDisplay(
  qty: number,
  volumeTiers: VolumeDiscountTier | undefined,
  row?: LandingStarsPriceRow | null,
  options?: { retailUzsPerUnit?: number; fallbackRetailTotal?: number },
): { saleUzs: number; retailUzs: number; badge: string; volumePct: number } {
  const volumePct = resolveVolumeDiscountPercent(volumeTiers, qty);
  const badge = landingStarsVolumeBadge(qty, volumeTiers);
  const before = row?.amount_fiat_before_discount;
  const retailUzs =
    before != null && String(before).trim() !== ""
      ? Math.round(Number(before))
      : options?.fallbackRetailTotal != null
        ? Math.round(options.fallbackRetailTotal)
        : options?.retailUzsPerUnit != null
          ? Math.round(options.retailUzsPerUnit * qty)
          : 0;
  let saleUzs = row ? Math.round(Number(row.amount_fiat)) : Math.round(applyStackedDiscounts(retailUzs, volumePct, 0));
  if (!Number.isFinite(saleUzs) || saleUzs <= 0) {
    saleUzs = Math.round(applyStackedDiscounts(retailUzs, volumePct, 0));
  }
  const sale = Number.isFinite(saleUzs) ? saleUzs : retailUzs;
  return { saleUzs: sale, retailUzs, badge, volumePct };
}

export function starsFiatTotalForQty(
  retailUzsPerStar: number,
  qty: number,
  volumeTiers: VolumeDiscountTier | undefined,
  row?: LandingStarsPriceRow | null,
): { saleUzs: number; retailUzs: number; badge: string; volumePct: number } {
  return landingTierFiatDisplay(qty, volumeTiers, row, { retailUzsPerUnit: retailUzsPerStar });
}

export type LandingPremiumPricingPayload = {
  items: LandingStarsPriceRow[];
  volume_discounts?: VolumeDiscountTier;
};

const LANDING_PREMIUM_MONTHS = [3, 6, 12] as const;

export function landingPremiumTierMonths(items: LandingStarsPriceRow[]): number[] {
  const fromApi = items.map((r) => r.quantity);
  if (fromApi.length) return fromApi;
  return [...LANDING_PREMIUM_MONTHS];
}

export function fetchLandingPremiumPricing(): Promise<LandingPremiumPricingPayload> {
  return apiFetch<LandingPremiumPricingPayload>("/public/premium-pricing", {
    skipAuthRefresh: true,
  });
}

export async function fetchLandingStarsPricing(): Promise<LandingStarsPricingPayload> {
  const cached = peekLandingStarsPricing();
  if (cached) return cached;

  const data = await apiFetch<LandingStarsPricingPayload>("/public/stars-pricing", {
    skipAuthRefresh: true,
  });

  if (typeof sessionStorage !== "undefined" && data.items?.length) {
    try {
      sessionStorage.setItem(SESSION_KEY, JSON.stringify(data));
    } catch {
      /* quota */
    }
  }

  return data;
}