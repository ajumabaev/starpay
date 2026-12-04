import { stripLocale } from "@/lib/i18n/locale";

/** Marketing landing at locale root — no shop auth gate. */
export function isMarketingHomePath(pathname: string): boolean {
  const path = stripLocale(pathname || "/");
  return path === "/" || path === "" || path === "/marketing";
}

/** Fast guest boot — no Mini App auth required. Only the landing is public. */
export function isPublicGuestBootPath(pathname: string): boolean {
  return isMarketingHomePath(pathname);
}