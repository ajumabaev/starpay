"use client";

import { useEffect, useMemo, useState } from "react";

import { LandingStarsCalculator } from "@/components/landing/landing-stars-calculator";
import { StarsMark } from "@/components/icons/stars-mark";
import {
  buildLandingTiers,
  defaultUzsPerStar,
  LANDING_PRICE_TABS,
  type LandingPriceTab,
  type LandingPriceTier,
} from "@/components/landing/landing-pricing-data";
import { landingContainerClass } from "@/components/landing/landing-layout";
import { LandingReveal, LandingRevealGroup, LandingRevealItem } from "@/components/landing/landing-reveal";
import {
  landingPriceBannerLabelClassName,
  landingPriceBannerLinkClassName,
  landingPriceCardLinkClassName,
  landingPriceTabActiveClassName,
  landingPriceTabClassName,
  landingPriceTabInactiveClassName,
} from "@/components/landing/landing-button-class";
import { useAuth } from "@/components/auth-provider";
import { LocalizedLink } from "@/components/ui/localized-link";
import { CatalogMediaImage } from "@/components/ui/catalog-media-image";
import { ensureHttpsMediaUrl } from "@/lib/gift-assets";
import { LANDING_SHOP_PATH } from "@/lib/landing-urls";
import { DiscountBadge } from "@/components/ui/discount-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/cn";
import { formatFiatWithShortLabel } from "@/lib/currency-labels";
import { formatCrypto } from "@/lib/format";
import { dictionaries, premiumPeriodLabel, type Locale } from "@/lib/i18n";
import { fetchLandingGiftsPricing, type LandingGiftsPricingPayload } from "@/lib/landing-gifts-pricing";
import type { LandingServerData } from "@/lib/landing-server-data";
import {
  fetchLandingPremiumPricing,
  fetchLandingStarsPricing,
  landingPremiumTierMonths,
  landingStarsTierQuantities,
  landingTierFiatDisplay,
  retailUzsPerStarFromPricing,
  type LandingStarsPriceRow,
  type LandingStarsPricingPayload,
  type LandingPremiumPricingPayload,
} from "@/lib/landing-stars-pricing";
import { giftDisplayTitle, type TelegramGift } from "@/lib/gifts";
import { type VolumeDiscountTier } from "@/lib/orders";

function tierTitle(t: Record<string, string>, tier: LandingPriceTier): string {
  const raw = t[tier.titleKey] ?? tier.titleKey;
  if (tier.titleKey === "landingPriceStarsAmount") {
    return raw.replace("{count}", formatCrypto(tier.quantity));
  }
  if (tier.subtitleKey) {
    return `${raw} · ${t[tier.subtitleKey]}`;
  }
  return raw;
}

function parseUsdUzsRate(value: string | undefined | null): number | null {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? n : null;
}

export function LandingPricing({
  locale,
  usdUzsRate,
  starsVolumeDiscounts,
  serverData,
  className,
}: {
  locale: Locale;
  usdUzsRate?: string | null;
  starsVolumeDiscounts?: VolumeDiscountTier;
  /** Public-API snapshot rendered into the HTML; client fetches only fill what it lacks. */
  serverData: LandingServerData;
  className?: string;
}) {
  const t = dictionaries[locale];
  const { publicConfig } = useAuth();
  const [tab, setTab] = useState<LandingPriceTab>("stars");
  const [calcStars, setCalcStars] = useState("1000");
  // Server snapshot is locale-bound (gift titles); the first render always uses it so
  // hydration matches the HTML. Session-cached client data is only a fallback in the effect.
  const serverGifts = serverData.locale === locale ? serverData.gifts : null;
  const [starsPricing, setStarsPricing] = useState<LandingStarsPricingPayload | null>(serverData.stars);
  const [premiumPricing, setPremiumPricing] = useState<LandingPremiumPricingPayload | null>(serverData.premium);
  const [starsPricingLoading, setStarsPricingLoading] = useState(!serverData.stars);
  const [premiumPricingLoading, setPremiumPricingLoading] = useState(!serverData.premium);
  const [giftsPricing, setGiftsPricing] = useState<LandingGiftsPricingPayload | null>(serverGifts);
  const [giftsPricingLoading, setGiftsPricingLoading] = useState(!serverGifts);

  useEffect(() => {
    const needStars = !serverData.stars;
    const needPremium = !serverData.premium;
    const needGifts = !(serverData.locale === locale && serverData.gifts);
    if (!needStars && !needPremium && !needGifts) return;

    let cancelled = false;
    void Promise.all([
      needStars ? fetchLandingStarsPricing().catch(() => null) : null,
      needPremium ? fetchLandingPremiumPricing().catch(() => null) : null,
      needGifts ? fetchLandingGiftsPricing(locale).catch(() => null) : null,
    ]).then(([stars, premium, gifts]) => {
      if (cancelled) return;
      if (stars) setStarsPricing(stars);
      if (premium) setPremiumPricing(premium);
      if (gifts) setGiftsPricing(gifts);
    }).finally(() => {
      if (!cancelled) {
        setStarsPricingLoading(false);
        setPremiumPricingLoading(false);
        setGiftsPricingLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [locale, serverData]);

  const retailUzsPerStar = useMemo(() => {
    return (
      retailUzsPerStarFromPricing(starsPricing?.items ?? [], starsPricing?.uzs_per_star) ??
      defaultUzsPerStar(parseUsdUzsRate(usdUzsRate))
    );
  }, [starsPricing, usdUzsRate]);

  const tiersByTab = useMemo(() => buildLandingTiers(retailUzsPerStar), [retailUzsPerStar]);

  const starsVolumeTiers = useMemo(
    () =>
      starsVolumeDiscounts ??
      starsPricing?.volume_discounts ??
      publicConfig?.stars_volume_discounts,
    [starsVolumeDiscounts, starsPricing?.volume_discounts, publicConfig?.stars_volume_discounts],
  );

  const premiumVolumeTiers = useMemo(
    () =>
      premiumPricing?.volume_discounts ?? publicConfig?.premium_volume_discounts,
    [premiumPricing?.volume_discounts, publicConfig?.premium_volume_discounts],
  );

  const starsPriceByQty = useMemo(() => {
    const map = new Map<number, LandingStarsPriceRow>();
    for (const row of starsPricing?.items ?? []) {
      map.set(row.quantity, row);
    }
    return map;
  }, [starsPricing]);

  const premiumPriceByMonths = useMemo(() => {
    const map = new Map<number, LandingStarsPriceRow>();
    for (const row of premiumPricing?.items ?? []) {
      map.set(row.quantity, row);
    }
    return map;
  }, [premiumPricing]);

  const tiers = useMemo(() => {
    if (tab === "stars") {
      const qtys = landingStarsTierQuantities(starsPricing?.items ?? []);
      return qtys.map((quantity) => ({
        id: `stars-${quantity}`,
        titleKey: "landingPriceStarsAmount",
        quantity,
        uzs: Math.round(quantity * retailUzsPerStar),
      })) satisfies LandingPriceTier[];
    }
    if (tab === "premium") {
      const monthsList = landingPremiumTierMonths(premiumPricing?.items ?? []);
      return monthsList.map((months) => {
        const fallback = tiersByTab.premium.find((x) => x.quantity === months);
        return {
          id: `premium-${months}`,
          titleKey: "landingPricePremium3",
          quantity: months,
          uzs: fallback?.uzs ?? 0,
        } satisfies LandingPriceTier;
      });
    }
    return [];
  }, [tab, tiersByTab, starsPricing, premiumPricing, retailUzsPerStar]);

  const giftItems = giftsPricing?.items ?? [];

  const activeVolumeTiers = tab === "premium" ? premiumVolumeTiers : starsVolumeTiers;
  const catalogLoading =
    tab === "stars" ? starsPricingLoading : tab === "premium" ? premiumPricingLoading : giftsPricingLoading;


  return (
    <section
      id="landing-pricing"
      className={cn(
        "landing-pricing flex min-h-dvh flex-col justify-start bg-background py-14 sm:py-16 lg:py-20",
        className,
      )}
    >
      <div className={landingContainerClass}>
        <LandingReveal className="mb-8 sm:mb-10">
          <h2 className="text-2xl font-bold uppercase tracking-tight text-foreground sm:text-[32px]">
            {t.landingPriceSectionTitle}
          </h2>
        </LandingReveal>

        <LandingReveal className="mb-6">
          <div
            className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0"
            role="tablist"
            aria-label={t.landingPriceTabsAria}
          >
          {LANDING_PRICE_TABS.map(({ id, labelKey }) => {
            const active = tab === id;
            return (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={active}
                className={cn(
                  landingPriceTabClassName,
                  active ? landingPriceTabActiveClassName : landingPriceTabInactiveClassName,
                )}
                onClick={() => setTab(id)}
              >
                {t[labelKey]}
              </button>
            );
          })}
          </div>
        </LandingReveal>

        <div
          className={cn(
            "grid gap-6",
            tab === "stars" &&
              "lg:grid-cols-[minmax(0,1fr)_minmax(17.5rem,22rem)] lg:items-start lg:gap-8",
          )}
        >
          <PriceTierGrid
            key={tab}
            tab={tab}
            role="tabpanel"
            aria-label={t[LANDING_PRICE_TABS.find((x) => x.id === tab)!.labelKey]}
          >
            {tab === "gifts" ? (
              giftsPricingLoading && !giftItems.length ? (
                Array.from({ length: 10 }, (_, i) => (
                  <LandingRevealItem key={`gift-skel-${i}`} className={i >= 6 ? "hidden lg:block" : undefined}>
                    <GiftLandingPriceCardSkeleton />
                  </LandingRevealItem>
                ))
              ) : (
                giftItems.map((gift) => (
                  <LandingRevealItem key={gift.gift_id}>
                    <GiftLandingPriceCard
                      locale={locale}
                      gift={gift}
                      loadingPrice={giftsPricingLoading}
                    />
                  </LandingRevealItem>
                ))
              )
            ) : (
              tiers.map((tier) => (
                <LandingRevealItem key={tier.id} className="h-full">
                  <PriceCard
                    locale={locale}
                    tier={tier}
                    tab={tab}
                    title={
                      tab === "premium"
                        ? premiumPeriodLabel(t, tier.quantity)
                        : tierTitle(t, tier)
                    }
                    volumeTiers={activeVolumeTiers}
                    productPriceRow={
                      tab === "stars"
                        ? starsPriceByQty.get(tier.quantity)
                        : tab === "premium"
                          ? premiumPriceByMonths.get(tier.quantity)
                          : undefined
                    }
                    retailUzsPerStar={retailUzsPerStar}
                    fallbackRetailTotal={tab === "premium" ? tier.uzs : undefined}
                    catalogLoading={catalogLoading}
                  />
                </LandingRevealItem>
              ))
            )}
          </PriceTierGrid>

          {tab === "stars" ? (
            <LandingReveal className="min-w-0">
            <LandingStarsCalculator
              locale={locale}
              title={t.landingPriceCalcTitle}
              inputAria={t.landingPriceCalcInputAria}
              volumeTiers={starsVolumeTiers}
              configVersion={publicConfig?.config_version}
              seedRows={starsPricing?.items ?? []}
              retailUzsPerStar={retailUzsPerStar}
              minQuantity={starsPricing?.min_quantity ?? 50}
              maxQuantity={starsPricing?.max_quantity ?? 3_000}
              value={calcStars}
              onValueChange={setCalcStars}
            />
            </LandingReveal>
          ) : null}
        </div>

        <LandingReveal>
        <LocalizedLink href={LANDING_SHOP_PATH} className={landingPriceBannerLinkClassName}>
          <span className="min-w-0 flex-1 [text-wrap:balance] text-left text-base font-semibold text-background sm:text-lg sm:text-xl">
            {t.landingPriceCtaTitle}
          </span>
          <span className={cn(landingPriceBannerLabelClassName, "w-full sm:w-auto")}>
            {t.landingCta}
          </span>
        </LocalizedLink>
        </LandingReveal>
      </div>
    </section>
  );
}

function PriceTierGrid({
  children,
  tab,
  className,
  role,
  "aria-label": ariaLabel,
}: {
  children: React.ReactNode;
  tab: LandingPriceTab;
  className?: string;
  role?: React.AriaRole;
  "aria-label"?: string;
}) {
  return (
    <LandingRevealGroup
      className={cn(
        "grid auto-rows-fr grid-cols-2 gap-3",
            tab === "stars" && "lg:grid-cols-4 xl:grid-cols-4",
        tab === "gifts" && "lg:grid-cols-5",
        tab === "premium" && "lg:grid-cols-3",
        className,
      )}
      role={role}
      aria-label={ariaLabel}
    >
      {children}
    </LandingRevealGroup>
  );
}

function PriceCard({
  locale,
  tier,
  tab,
  title,
  volumeTiers,
  productPriceRow,
  retailUzsPerStar,
  fallbackRetailTotal,
  catalogLoading,
}: {
  locale: Locale;
  tier: LandingPriceTier;
  tab: LandingPriceTab;
  title: string;
  volumeTiers?: VolumeDiscountTier;
  productPriceRow?: LandingStarsPriceRow;
  retailUzsPerStar: number;
  fallbackRetailTotal?: number;
  catalogLoading?: boolean;
}) {
  const isStars = tab === "stars";
  const isPremium = tab === "premium";

  const tierPricing = landingTierFiatDisplay(tier.quantity, volumeTiers, productPriceRow, {
    retailUzsPerUnit: isStars ? retailUzsPerStar : undefined,
    fallbackRetailTotal: isPremium ? fallbackRetailTotal : undefined,
  });

  const showRetail =
    tierPricing && tierPricing.retailUzs > tierPricing.saleUzs && tierPricing.badge;

  return (
    <LocalizedLink
      href={isStars ? "/stars" : "/premium"}
      className={cn(landingPriceCardLinkClassName, "h-full justify-center lg:gap-3 lg:px-4 lg:py-6")}
    >
      {isStars ? (
        <div className="mb-0 flex w-full flex-row items-center justify-center gap-2 lg:gap-2.5">
          {catalogLoading ? (
            <Skeleton className="h-4 w-12 rounded-full lg:h-6 lg:w-16" />
          ) : (
            <>
              <span className="text-sm font-semibold tabular-nums text-foreground lg:text-xl">
                {formatCrypto(tier.quantity)}
              </span>
              <StarsMark className="h-5 w-5 shrink-0 lg:h-7 lg:w-7" />
            </>
          )}
        </div>
      ) : (
        <div className="mb-0 flex w-full justify-center">
          <span className="text-center text-sm font-semibold text-foreground lg:text-xl">{title}</span>
        </div>
      )}

      <div className="flex flex-col items-center gap-1 lg:gap-1.5">
        {catalogLoading ? (
          <Skeleton className="h-5 w-24 rounded-full lg:h-6 lg:w-32" />
        ) : tierPricing ? (
          <>
            <div className="flex flex-wrap items-center justify-center gap-1.5">
              {tierPricing.badge ? <DiscountBadge label={tierPricing.badge} /> : null}
              {showRetail ? (
                <p className="text-xs font-medium tabular-nums text-muted-foreground line-through lg:text-sm">
                  {formatFiatWithShortLabel(locale, tierPricing.retailUzs, "UZS")}
                </p>
              ) : null}
            </div>
            <p className="text-center text-sm font-semibold tabular-nums text-primary lg:text-[17px]">
              {formatFiatWithShortLabel(locale, tierPricing.saleUzs, "UZS")}
            </p>
          </>
        ) : null}
      </div>
    </LocalizedLink>
  );
}

function GiftLandingPriceCardSkeleton() {
  return (
    <div
      className={cn(
        landingPriceCardLinkClassName,
        "aspect-[5/6] pointer-events-none hover:bg-surface",
      )}
      aria-hidden
    >
      <Skeleton className="aspect-square w-[68%] rounded-lg" />
      <Skeleton className="h-4 w-24 rounded-full lg:h-5 lg:w-28" />
      <Skeleton className="h-5 w-28 rounded-full lg:h-6 lg:w-32" />
    </div>
  );
}

function GiftLandingPriceCard({
  locale,
  gift,
  loadingPrice,
}: {
  locale: Locale;
  gift: TelegramGift;
  loadingPrice: boolean;
}) {
  const thumb = ensureHttpsMediaUrl(gift.thumb_url) || ensureHttpsMediaUrl(gift.preview_url) || "";
  const preview = ensureHttpsMediaUrl(gift.preview_url) || thumb;
  // thumb ≈ 128px (list), preview = 512px HQ — let the browser pick per device size / DPR.
  const imageSrcSet = thumb && preview && thumb !== preview ? `${thumb} 128w, ${preview} 512w` : undefined;
  const title = giftDisplayTitle(gift, locale) || gift.gift_id;
  const priceLabel =
    gift.amount_fiat != null && String(gift.amount_fiat).trim() !== ""
      ? formatFiatWithShortLabel(locale, Number(gift.amount_fiat), "UZS")
      : null;

  return (
    <LocalizedLink
      href={`/gifts/${encodeURIComponent(gift.gift_id)}`}
      className={cn(
        landingPriceCardLinkClassName,
        "aspect-[5/6] justify-center gap-2 p-3 lg:gap-2.5 lg:p-4",
      )}
    >
      <div className="flex min-h-0 w-full flex-1 items-center justify-center">
        <CatalogMediaImage
          src={preview}
          fallbackSrc={thumb}
          srcSet={imageSrcSet}
          sizes="(min-width: 1024px) 9vw, 34vw"
          variant="gift"
          fit="contain"
          surface={false}
          className="aspect-square h-auto w-[68%] rounded-lg bg-transparent"
          loading="lazy"
        />
      </div>
      <div className="flex w-full flex-col items-center gap-0.5 text-center lg:gap-1">
        <span className="w-full truncate text-xs font-medium text-muted-foreground xl:text-sm">
          {title}
        </span>
        {loadingPrice && !priceLabel ? (
          <Skeleton className="h-4 w-16 rounded-full lg:h-5 lg:w-20" />
        ) : priceLabel ? (
          <p className="text-sm font-semibold tabular-nums text-foreground xl:text-base">{priceLabel}</p>
        ) : (
          <Skeleton className="h-4 w-16 rounded-full lg:h-5 lg:w-20" />
        )}
      </div>
    </LocalizedLink>
  );
}