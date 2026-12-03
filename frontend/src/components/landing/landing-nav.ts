import { LANDING_HEADER_HEIGHT_PX } from "@/components/landing/landing-layout";

export const LANDING_SECTION_NAV = [
  { key: "landingNavProducts" as const, targetId: "landing-features" },
  { key: "landingNavHowToBuy" as const, targetId: "landing-steps" },
  { key: "landingNavPrices" as const, targetId: "landing-pricing" },
] as const;

export const LANDING_PRODUCT_NAV = [
  { key: "productStars" as const, targetId: "landing-feature-stars" },
  { key: "productPremium" as const, targetId: "landing-feature-premium" },
  { key: "productGifts" as const, targetId: "landing-feature-gifts" },
] as const;

const PRODUCT_SCROLL_TARGETS = new Set<string>([
  "landing-features",
  ...LANDING_PRODUCT_NAV.map((item) => item.targetId),
]);

function scrollWithHeaderOffset(el: HTMLElement) {
  const scroller = document.scrollingElement ?? document.documentElement;
  const top = el.getBoundingClientRect().top + scroller.scrollTop - LANDING_HEADER_HEIGHT_PX;
  window.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
}

/**
 * Products block + feature cards: manual header offset (nested targets).
 * Steps / pricing: `scroll-padding-top` on `html` + scrollIntoView (see globals.css).
 */
export function scrollToLandingId(id: string) {
  if (typeof document === "undefined") return;
  const el = document.getElementById(id);
  if (!el) return;

  if (PRODUCT_SCROLL_TARGETS.has(id)) {
    requestAnimationFrame(() => scrollWithHeaderOffset(el));
    return;
  }

  el.scrollIntoView({ behavior: "smooth", block: "start" });
}

export function scrollToLandingTop() {
  if (typeof document === "undefined") return;
  window.scrollTo({ top: 0, behavior: "smooth" });
}