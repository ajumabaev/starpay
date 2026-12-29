import { stripLocale } from "@/lib/i18n/locale";

/** Marketing landing at locale root — no shop auth gate. */
export function isMarketingHomePath(pathname: string): boolean {
  const path = stripLocale(pathname || "/");
  return path === "/" || path === "" || path === "/marketing";
}

/** Taplink offer page — public, indexable, no shop auth gate. */
export function isOfferPublicPath(pathname: string): boolean {
  const path = stripLocale(pathname || "/").replace(/\/$/, "") || "/";
  return path === "/offer";
}

/** PWA install trigger — guests can open the share link without a session. */
export function isInstallPublicPath(pathname: string): boolean {
  const path = stripLocale(pathname || "/").replace(/\/$/, "") || "/";
  return path === "/install";
}

/** Legal docs reachable without a session (bare layout, no auth gate). */
export function isLegalPublicPath(pathname: string): boolean {
  const path = stripLocale(pathname || "/");
  return (
    path === "/legal/terms" ||
    path === "/legal/privacy" ||
    path === "/legal/cookies" ||
    path === "/legal/refunds"
  );
}

/**
 * Public marketing surface (locale landing + legal docs) — not the authenticated shop.
 */
export function isLandingPublicPath(pathname: string): boolean {
  return (
    isMarketingHomePath(pathname) ||
    isLegalPublicPath(pathname) ||
    isOfferPublicPath(pathname) ||
    isInstallPublicPath(pathname)
  );
}

/** Fast guest boot — no Mini App auth required. */
export function isPublicGuestBootPath(pathname: string): boolean {
  return isLandingPublicPath(pathname);
}