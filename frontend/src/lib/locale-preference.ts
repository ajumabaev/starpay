import type { Locale } from "@/lib/i18n";
import { localeFromTelegramOrBrowser } from "@/lib/i18n";
import { isKnownLanguage, LOCALE_COOKIE } from "@/lib/i18n/locale";

const STORAGE_KEY = "starpay-locale";

let currentLocale: Locale = "en";

/** Non-React accessor for the API client (Accept-Language header). */
export function getCurrentLocale(): Locale {
  return currentLocale;
}

export function setCurrentLocale(next: Locale): void {
  currentLocale = next;
}

export function readStoredLocale(): Locale | null {
  if (typeof window === "undefined") return null;
  const stored = window.localStorage.getItem(STORAGE_KEY);
  return isKnownLanguage(stored) ? stored : null;
}

export function writeStoredLocale(next: Locale): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(STORAGE_KEY, next);
  setCurrentLocale(next);
  document.documentElement.lang = next;
  document.cookie = `${LOCALE_COOKIE}=${next}; path=/; max-age=${60 * 60 * 24 * 365}; SameSite=Lax`;
}

/** Resolve locale synchronously on the client (localStorage → Telegram → browser). */
export function detectClientLocale(): Locale {
  if (typeof window === "undefined") return "en";
  return readStoredLocale() ?? localeFromTelegramOrBrowser();
}

export function applyClientLocale(next: Locale): void {
  setCurrentLocale(next);
  document.documentElement.lang = next;
}
