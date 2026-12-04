import { stripLocale } from "@/lib/i18n/locale";

/** Marketing landing at locale root — no shop auth gate. */
export function isMarketingHomePath(pathname: string): boolean {
  const path = stripLocale(pathname || "/");
  return path === "/" || path === "" || path === "/marketing";
}

/** Legal docs reachable without Telegram session (bare layout). */
export function isLegalPublicPath(pathname: string): boolean {
  const path = stripLocale(pathname || "/");
  return path === "/legal/terms" || path === "/legal/privacy" || path === "/legal/cookies";
}

/** Fast guest boot — no Mini App auth required. */
export function isPublicGuestBootPath(pathname: string): boolean {
  return isMarketingHomePath(pathname) || isLegalPublicPath(pathname);
}