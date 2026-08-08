import type { AppCurrencyId } from "@/lib/i18n/locale";
import { isKnownCurrency } from "@/lib/i18n/locale";

const STORAGE_KEY = "starpay-currency";

const RU_TIMEZONES = new Set([
  "Europe/Moscow",
  "Europe/Samara",
  "Europe/Volgograd",
  "Europe/Kaliningrad",
  "Europe/Saratov",
  "Europe/Ulyanovsk",
  "Europe/Astrakhan",
  "Europe/Kirov",
  "Asia/Yekaterinburg",
  "Asia/Omsk",
  "Asia/Novosibirsk",
  "Asia/Barnaul",
  "Asia/Tomsk",
  "Asia/Novokuznetsk",
  "Asia/Krasnoyarsk",
  "Asia/Irkutsk",
  "Asia/Chita",
  "Asia/Yakutsk",
  "Asia/Vladivostok",
  "Asia/Sakhalin",
  "Asia/Magadan",
  "Asia/Kamchatka",
  "Asia/Anadyr",
]);

/** Detect display currency from IANA timezone (create / first-hydrate only). */
export function detectPreferredCurrency(timezoneName?: string | null): AppCurrencyId {
  const tz = (timezoneName || "").trim();

  if (tz === "Asia/Tashkent") return "UZS";
  if (RU_TIMEZONES.has(tz)) return "RUB";
  return "USD";
}

export function readStoredCurrency(): AppCurrencyId | null {
  if (typeof window === "undefined") return null;
  const stored = window.localStorage.getItem(STORAGE_KEY);
  return isKnownCurrency(stored) ? stored : null;
}

export function writeStoredCurrency(next: AppCurrencyId): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(STORAGE_KEY, next);
}
