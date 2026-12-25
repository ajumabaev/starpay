import type { LandingGiftsPricingPayload } from "@/lib/landing-gifts-pricing";
import type {
  LandingPremiumPricingPayload,
  LandingStarsPricingPayload,
} from "@/lib/landing-stars-pricing";
import type { Locale } from "@/lib/i18n/locale";
import type { VolumeDiscountTier } from "@/lib/orders";

/** Public config subset the landing needs; mirrors `/public/config`. */
export type LandingServerConfig = {
  usd_uzs_rate?: string;
  bot_username?: string;
  community_url?: string;
  support_url?: string;
  stars_volume_discounts?: VolumeDiscountTier;
  premium_volume_discounts?: VolumeDiscountTier;
};

/** Serializable snapshot rendered into the landing HTML (crawlers see real prices). */
export type LandingServerData = {
  locale: Locale;
  /** UTC calendar day (YYYY-MM-DD) the snapshot was taken. */
  updatedAt: string;
  config: LandingServerConfig | null;
  stars: LandingStarsPricingPayload | null;
  premium: LandingPremiumPricingPayload | null;
  gifts: LandingGiftsPricingPayload | null;
};

const REVALIDATE_SECONDS = 600;
const FETCH_TIMEOUT_MS = 2500;

async function fetchPublicJson<T>(path: string): Promise<T | null> {
  const base = process.env.API_INTERNAL_URL || "http://127.0.0.1:8000/api";
  try {
    const res = await fetch(`${base}${path}`, {
      headers: { Accept: "application/json" },
      next: { revalidate: REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch (error) {
    console.warn(`[landing] public API ${path} unavailable:`, error instanceof Error ? error.message : error);
    return null;
  }
}

/** Taplink only needs bot/support config — skip landing price payloads. */
export type OfferServerData = {
  updatedAt: string;
  config: LandingServerConfig | null;
};

export async function getOfferServerData(): Promise<OfferServerData> {
  const config = await fetchPublicJson<LandingServerConfig>("/public/config");
  return {
    updatedAt: new Date().toISOString().slice(0, 10),
    config,
  };
}

/** Public data for the landing page. Any failed call degrades to `null` (client fallback). */
export async function getLandingServerData(locale: Locale): Promise<LandingServerData> {
  const [config, stars, premium, gifts] = await Promise.all([
    fetchPublicJson<LandingServerConfig>("/public/config"),
    fetchPublicJson<LandingStarsPricingPayload>("/public/stars-pricing"),
    fetchPublicJson<LandingPremiumPricingPayload>("/public/premium-pricing"),
    fetchPublicJson<LandingGiftsPricingPayload>(`/public/gifts-pricing?locale=${encodeURIComponent(locale)}`),
  ]);

  return {
    locale,
    updatedAt: new Date().toISOString().slice(0, 10),
    config,
    stars: stars?.items?.length ? stars : null,
    premium: premium?.items?.length ? premium : null,
    gifts: gifts?.items?.length ? gifts : null,
  };
}
