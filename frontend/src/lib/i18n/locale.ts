export type Locale = "en" | "ru" | "uz";

export type AppLanguageId = Locale;

export type AppCurrencyId = "USD" | "RUB" | "UZS";

export const APP_CURRENCIES: readonly AppCurrencyId[] = ["USD", "RUB", "UZS"] as const;

export const APP_LANGUAGES: readonly { id: Locale; label: string }[] = [
  { id: "en", label: "English" },
  { id: "ru", label: "Русский" },
  { id: "uz", label: "O‘zbekcha" },
] as const;

export function isKnownCurrency(value: string | null | undefined): value is AppCurrencyId {
  return value === "USD" || value === "RUB" || value === "UZS";
}

export const LOCALES: readonly Locale[] = APP_LANGUAGES.map((language) => language.id);

export const DEFAULT_LOCALE: Locale = APP_LANGUAGES[0].id;

export const LOCALE_COOKIE = "starpay-locale";

export function isKnownLanguage(value: string | null | undefined): value is Locale {
  return value === "en" || value === "ru" || value === "uz";
}

export function getLanguageLabel(id: Locale): string {
  return APP_LANGUAGES.find((l) => l.id === id)?.label ?? id;
}

export function isLocale(value: string | null | undefined): value is Locale {
  return isKnownLanguage(value);
}

export function getLocaleFromPathname(pathname: string): Locale | null {
  const first = pathname.split("/")[1];
  return isLocale(first) ? first : null;
}

export function stripLocale(pathname: string): string {
  const locale = getLocaleFromPathname(pathname);
  if (!locale) return pathname;
  const rest = pathname.slice(locale.length + 1);
  return rest === "" ? "/" : rest;
}

export function localizePath(path: string, locale: Locale): string {
  if (!path.startsWith("/")) return path;
  if (path.startsWith("/api/") || path === "/api") return path;
  if (getLocaleFromPathname(path)) return path;
  return path === "/" ? `/${locale}` : `/${locale}${path}`;
}

export function swapLocale(pathname: string, locale: Locale): string {
  return localizePath(stripLocale(pathname), locale);
}
