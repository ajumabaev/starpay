import { LOCALES } from "@/lib/i18n/locale";

export const SITE_URL = (
  process.env.NEXT_PUBLIC_SITE_URL ?? "http://127.0.0.1"
).replace(/\/$/, "");

export const SITE_NAME = "Bitz";

export const DEFAULT_TITLE = "Bitz — Buy GRAM";
export const DEFAULT_DESCRIPTION =
  "Bitz Telegram WebApp — buy GRAM with fiat safely and instantly.";

export function languageAlternates(path: string): Record<string, string> {
  const suffix = path === "/" ? "" : path;
  const alternates: Record<string, string> = {};
  for (const locale of LOCALES) {
    alternates[locale] = `${SITE_URL}/${locale}${suffix}`;
  }
  alternates["x-default"] = `${SITE_URL}/${LOCALES[0]}${suffix}`;
  return alternates;
}

export const INDEXABLE_PATHS = ["/"] as const;
