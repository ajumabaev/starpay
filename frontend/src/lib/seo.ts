import { getLocaleFromPathname, LOCALES, stripLocale, type Locale } from "@/lib/i18n/locale";

export const SITE_URL = (
  process.env.NEXT_PUBLIC_SITE_URL ?? "http://127.0.0.1"
).replace(/\/$/, "");

export const SITE_NAME = "StarPay";

/** Set by proxy.ts so the root layout can render <html lang> on the server. */
export const LOCALE_REQUEST_HEADER = "x-starpay-locale";

export const OG_LOCALES: Record<Locale, string> = {
  en: "en_US",
  ru: "ru_RU",
  uz: "uz_UZ",
};

export function absoluteUrl(path: string): string {
  return `${SITE_URL}${path.startsWith("/") ? path : `/${path}`}`;
}

export function localizedUrl(locale: Locale, path: string): string {
  const suffix = path === "/" ? "" : path;
  return `${SITE_URL}/${locale}${suffix}`;
}

/**
 * hreflang map for one page. `ru-UZ` / `uz-UZ` point at the same URLs as `ru` / `uz`
 * so the Uzbekistan audience is addressed explicitly; `x-default` is the English page.
 */
export function languageAlternates(path: string): Record<string, string> {
  const alternates: Record<string, string> = {};
  for (const locale of LOCALES) {
    alternates[locale] = localizedUrl(locale, path);
  }
  alternates["ru-UZ"] = alternates.ru;
  alternates["uz-UZ"] = alternates.uz;
  alternates["x-default"] = localizedUrl(LOCALES[0], path);
  return alternates;
}

/** Canonical + hreflang for a page, ready for `Metadata.alternates`. */
export function pageAlternates(locale: Locale, path: string) {
  return {
    canonical: localizedUrl(locale, path),
    languages: languageAlternates(path),
  };
}

/** Paths (without locale) that must be crawlable and indexed. */
export const LEGAL_PATHS = ["/legal/terms", "/legal/privacy", "/legal/cookies", "/legal/refunds"] as const;
export const OFFER_PATH = "/offer";
export const INDEXABLE_PATHS = ["/", OFFER_PATH, ...LEGAL_PATHS] as const;

/** Everything except the landing and legal docs sits behind the auth gate. */
export function isPrivateAppPath(pathname: string): boolean {
  if (!getLocaleFromPathname(pathname)) return false;
  const path = stripLocale(pathname).replace(/\/$/, "") || "/";
  return !(INDEXABLE_PATHS as readonly string[]).includes(path);
}

/** Search-engine verification tokens (optional, public by design). */
const bingVerification = process.env.NEXT_PUBLIC_BING_VERIFICATION || undefined;

export const SEO_VERIFICATION = {
  google: process.env.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION || undefined,
  yandex: process.env.NEXT_PUBLIC_YANDEX_VERIFICATION || undefined,
  other: bingVerification ? { "msvalidate.01": bingVerification } : undefined,
};
