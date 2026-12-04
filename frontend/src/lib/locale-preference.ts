import type { Locale } from "@/lib/i18n";
import { localeFromTelegramOrBrowser } from "@/lib/i18n";
import {
  DEFAULT_LOCALE,
  getLocaleFromPathname,
  isKnownLanguage,
  LOCALE_COOKIE,
} from "@/lib/i18n/locale";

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

export function readCookieLocale(): Locale | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${LOCALE_COOKIE.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}=([^;]*)`));
  const value = match?.[1] ? decodeURIComponent(match[1]) : null;
  return isKnownLanguage(value) ? value : null;
}

export function readPersistedLocale(): Locale | null {
  return readStoredLocale() ?? readCookieLocale();
}

/**
 * Locale for first paint (splash, hydration) — same priority as the inline boot script:
 * persisted preference → Telegram/browser → URL segment → default.
 * Never prefer bare URL over stored/Telegram (that caused EN flash on /ru users).
 */
export function resolveBootLocale(pathname?: string): Locale {
  if (typeof window === "undefined") {
    const fromUrl = pathname ? getLocaleFromPathname(pathname) : null;
    return fromUrl ?? DEFAULT_LOCALE;
  }

  const persisted = readPersistedLocale();
  if (persisted) {
    setCurrentLocale(persisted);
    return persisted;
  }

  // Telegram profile language beats the URL (Mini App entry is always /en/shop).
  const tgLang = (window as unknown as { Telegram?: { WebApp?: { initDataUnsafe?: { user?: { language_code?: string } } } } })
    .Telegram?.WebApp?.initDataUnsafe?.user?.language_code?.slice(0, 2);
  if (isKnownLanguage(tgLang)) {
    setCurrentLocale(tgLang);
    return tgLang;
  }

  // An explicit URL locale wins over the browser language (same order as the inline boot
  // script) — crawlers and shared links must stay on the language they point to.
  const path = pathname ?? window.location.pathname;
  const fromUrl = getLocaleFromPathname(path);
  if (fromUrl) {
    setCurrentLocale(fromUrl);
    return fromUrl;
  }

  const detected = localeFromTelegramOrBrowser();
  setCurrentLocale(detected);
  return detected;
}

export function writeStoredLocale(next: Locale): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(STORAGE_KEY, next);
  setCurrentLocale(next);
  document.documentElement.lang = next;
  document.cookie = `${LOCALE_COOKIE}=${next}; path=/; max-age=${60 * 60 * 24 * 365}; SameSite=Lax`;
}

/** Resolve locale synchronously on the client (localStorage → cookie → Telegram → browser). */
export function detectClientLocale(): Locale {
  if (typeof window === "undefined") return DEFAULT_LOCALE;
  return readPersistedLocale() ?? localeFromTelegramOrBrowser();
}

export function applyClientLocale(next: Locale): void {
  setCurrentLocale(next);
  document.documentElement.lang = next;
}
