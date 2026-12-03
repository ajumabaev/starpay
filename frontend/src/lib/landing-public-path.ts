import { stripLocale } from "@/lib/i18n/locale";

/** Browser legal pages — reachable without Telegram session (auth gate bypass). */
export function isLandingPublicPath(pathname: string): boolean {
  const path = stripLocale(pathname || "/");
  return path === "/legal/terms" || path === "/legal/privacy" || path === "/legal/cookies";
}