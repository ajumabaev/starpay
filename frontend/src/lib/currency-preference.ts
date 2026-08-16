import type { AppCurrencyId } from "@/lib/i18n/locale";
import { isKnownCurrency } from "@/lib/i18n/locale";

const STORAGE_KEY = "starpay-currency";

/** Official IANA zones for UZ (UTC+5, two names). */
const UZ_TIMEZONES = new Set(["Asia/Tashkent", "Asia/Samarkand"]);

/** IANA zone.tab country=RU. */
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
  "Asia/Khandyga",
  "Asia/Vladivostok",
  "Asia/Ust-Nera",
  "Asia/Sakhalin",
  "Asia/Magadan",
  "Asia/Srednekolymsk",
  "Asia/Kamchatka",
  "Asia/Anadyr",
]);

const PLACEHOLDER_TIMEZONES = new Set([
  "",
  "UTC",
  "Etc/UTC",
  "GMT",
  "Etc/GMT",
  "Etc/GMT0",
  "Etc/GMT+0",
  "Etc/GMT-0",
  "Zulu",
  "UCT",
  "Universal",
  "Greenwich",
]);

export function isPlaceholderTimezone(name?: string | null): boolean {
  const tz = (name || "").trim();
  if (!tz) return true;
  if (PLACEHOLDER_TIMEZONES.has(tz)) return true;
  return tz.startsWith("Etc/GMT");
}

/** Detect display currency from IANA timezone. Default USD. */
export function detectPreferredCurrency(timezoneName?: string | null): AppCurrencyId {
  const tz = (timezoneName || "").trim();
  if (UZ_TIMEZONES.has(tz)) return "UZS";
  if (RU_TIMEZONES.has(tz)) return "RUB";
  return "USD";
}

export function clientTimezone(): string | null {
  if (typeof Intl === "undefined") return null;
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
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
