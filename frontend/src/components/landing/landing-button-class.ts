import { cn } from "@/lib/cn";

/** Primary shop CTA — same chrome as app bottom nav CTA, intrinsic width. */
export const landingShopCtaClassName = cn(
  "landing-shop-cta",
  "inline-flex h-[var(--mobile-bottom-nav-height)] w-auto items-center justify-center rounded-full px-6",
  "bg-primary text-sm font-semibold text-primary-foreground",
  "hover:bg-primary-hover",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
  "disabled:pointer-events-none disabled:opacity-60",
);

/** Visual “chip” inside the price-list banner (not a nested control). */
export const landingPriceBannerLabelClassName = cn(
  "inline-flex h-14 w-auto shrink-0 items-center justify-center rounded-full px-7",
  "bg-header text-base font-semibold text-foreground",
  "hover:bg-surface-hover",
);

/** Whole price-list footer banner — one tap target, no hover chrome. */
export const landingPriceBannerLinkClassName = cn(
  "mt-10 flex w-full flex-col gap-4 rounded-2xl bg-primary px-5 py-6 no-underline",
  "sm:mt-12 sm:flex-row sm:items-center sm:justify-between sm:gap-6 sm:px-8 sm:py-8",
  "hover:bg-primary active:bg-primary",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
);

export const landingHeaderShopCtaClassName = cn(
  "landing-header-shop-cta",
  "inline-flex h-10 w-auto shrink-0 items-center justify-center rounded-full px-3.5 sm:h-11 sm:px-5",
  "bg-primary text-xs font-semibold text-primary-foreground",
  "hover:bg-primary-hover",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
);

/** Pricing section tabs (Stars / Premium / Gifts). */
export const landingPriceTabClassName = cn(
  "landing-price-tab",
  "inline-flex h-11 shrink-0 items-center rounded-full px-4 text-[14px] font-medium sm:h-10",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
);

export const landingPriceTabActiveClassName = "bg-primary text-primary-foreground hover:bg-primary-hover";
export const landingPriceTabInactiveClassName = "bg-surface text-foreground hover:bg-surface-hover";

/** Stars / Premium / Gifts price tiles — same shop URL as header CTA, subtle hover. */
export const landingPriceCardLinkClassName = cn(
  "landing-price-card-link",
  "relative flex w-full min-w-0 max-w-none flex-col items-center gap-2.5 rounded-2xl bg-surface p-4",
  "no-underline hover:bg-surface-hover",
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
);