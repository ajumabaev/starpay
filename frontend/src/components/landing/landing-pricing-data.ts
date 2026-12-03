import type { ComponentType } from "react";
import { Crown, Gift, Star } from "@phosphor-icons/react";

export type LandingPriceTab = "stars" | "premium" | "gifts";

export type LandingPriceTier = {
  id: string;
  titleKey: string;
  subtitleKey?: string;
  /** Stars count, months, or gift stars — used in calculator when tab is stars. */
  quantity: number;
  /** Display price in UZS (indicative; refreshed from rate when possible). */
  uzs: number;
  popular?: boolean;
};

export const LANDING_PRICE_TAB_ICONS: Record<
  LandingPriceTab,
  ComponentType<{ size?: number; weight?: "fill" | "regular" }>
> = {
  stars: Star,
  premium: Crown,
  gifts: Gift,
};

export const LANDING_PRICE_TABS: { id: LandingPriceTab; labelKey: string }[] = [
  { id: "stars", labelKey: "landingPriceTabStars" },
  { id: "premium", labelKey: "landingPriceTabPremium" },
  { id: "gifts", labelKey: "landingPriceTabGifts" },
];

/** Indicative tiers — UZS scales with qty × uzsPerStar for stars tab. */
export function buildLandingTiers(uzsPerStar: number): Record<LandingPriceTab, LandingPriceTier[]> {
  const star = (qty: number, popular?: boolean): LandingPriceTier => ({
    id: `stars-${qty}`,
    titleKey: "landingPriceStarsAmount",
    subtitleKey: undefined,
    quantity: qty,
    uzs: Math.round(qty * uzsPerStar),
    popular,
  });

  return {
    stars: [star(500), star(1000), star(2500), star(5000)],
    premium: [
      {
        id: "premium-3",
        titleKey: "landingPricePremium3",
        quantity: 3,
        uzs: Math.round(uzsPerStar * 1200),
      },
      {
        id: "premium-6",
        titleKey: "landingPricePremium6",
        quantity: 6,
        uzs: Math.round(uzsPerStar * 2200),
      },
      {
        id: "premium-12",
        titleKey: "landingPricePremium12",
        quantity: 12,
        uzs: Math.round(uzsPerStar * 4000),
      },
    ],
    gifts: [
      {
        id: "gift-15",
        titleKey: "landingPriceGift15",
        quantity: 15,
        uzs: Math.round(uzsPerStar * 15),
      },
      {
        id: "gift-25",
        titleKey: "landingPriceGift25",
        quantity: 25,
        uzs: Math.round(uzsPerStar * 25),
        popular: true,
      },
      {
        id: "gift-50",
        titleKey: "landingPriceGift50",
        quantity: 50,
        uzs: Math.round(uzsPerStar * 50),
      },
      {
        id: "gift-100",
        titleKey: "landingPriceGift100",
        quantity: 100,
        uzs: Math.round(uzsPerStar * 100),
      },
    ],
  };
}

export function defaultUzsPerStar(usdUzsRate: number | null): number {
  if (usdUzsRate && usdUzsRate > 0) {
    // Indicative Telegram Stars sell-through (~$0.0305/star at shelf).
    return Math.max(300, Math.round(usdUzsRate * 0.0305));
  }
  return 369;
}